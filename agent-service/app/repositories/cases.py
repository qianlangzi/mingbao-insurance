from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

from sqlalchemy import delete, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.exceptions import ApplicationError
from app.infra.tables import cases, documents, events, messages, snapshots
from app.models import CN_TZ, now
from app.repositories import audit
from app.repositories.leases import OperationLeases

CORE_KEYS = {column.name for column in cases.c} - {"plate", "vin", "workflow"}
CHILD_KEYS = {"documents", "messages", "events", *snapshots}


class CaseRepository:
    def __init__(self, database):
        self.db = database
        self.leases = OperationLeases(database)

    @staticmethod
    def scope(actor):
        return (
            cases.c.salesperson_id == actor["salesperson_id"]
            if actor["role"] == "salesperson"
            else cases.c.owner_id == actor["id"]
        )

    def get(self, case_id, actor):
        # Load the aggregate from one database snapshot even when another request updates it.
        with self.db.engine.connect().execution_options(
            isolation_level="REPEATABLE READ"
        ) as connection:
            row = (
                connection.execute(select(cases).where(cases.c.id == case_id, self.scope(actor)))
                .mappings()
                .first()
            )
            if not row:
                raise ApplicationError("会话不存在或无权访问", 404)
            return self.hydrate(connection, row)

    @staticmethod
    def hydrate(connection, row):
        case = {key: row[key] for key in CORE_KEYS}
        case.update(row["workflow"])
        for key in ("created_at", "updated_at"):
            case[key] = case[key].astimezone(CN_TZ).isoformat(timespec="microseconds")
        case_id = case["id"]
        case["documents"] = {
            r.kind: {**r.data, "object_key": r.object_key}
            for r in connection.execute(select(documents).where(documents.c.case_id == case_id))
        }
        case["messages"] = list(
            connection.execute(
                select(messages.c.data)
                .where(messages.c.case_id == case_id)
                .order_by(messages.c.position)
            ).scalars()
        )
        case["events"] = list(
            connection.execute(
                select(events.c.data).where(events.c.case_id == case_id).order_by(events.c.position)
            ).scalars()
        )
        for key, table in snapshots.items():
            case[key] = connection.execute(
                select(table.c.data).where(table.c.case_id == case_id)
            ).scalar_one_or_none()
        return case

    def summaries(self, actor, limit=100, offset=0):
        fields = [
            cases.c[key]
            for key in (
                "id",
                "title",
                "stage",
                "updated_at",
                "salesperson_id",
                "vehicle_confirmed",
                "plan_confirmed",
                "info_confirmed",
            )
        ]
        quote, handoff = snapshots["quote"], snapshots["handoff"]
        query = (
            select(*fields, quote.c.data.label("quote"), handoff.c.data.label("handoff"))
            .select_from(cases.outerjoin(quote).outerjoin(handoff))
            .where(self.scope(actor))
            .order_by(cases.c.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        with self.db.engine.connect() as connection:
            rows = [dict(row) for row in connection.execute(query).mappings()]
        for row in rows:
            value = row.pop("quote")
            row["premium_cents"] = value["total_cents"] if value else None
        return rows

    @staticmethod
    def values(case):
        values = {key: case[key] for key in CORE_KEYS}
        for key in ("created_at", "updated_at"):
            values[key] = datetime.fromisoformat(values[key])
        values.update(
            plate=case["vehicle"].get("plate") or None,
            vin=case["vehicle"].get("vin") or None,
            workflow={k: v for k, v in case.items() if k not in CORE_KEYS | CHILD_KEYS},
        )
        return values

    @staticmethod
    def save_children(connection, case, message_start=0, event_start=0):
        case_id = case["id"]
        for kind, document in case["documents"].items():
            data = {k: v for k, v in document.items() if k != "object_key"}
            statement = pg_insert(documents).values(
                case_id=case_id, kind=kind, object_key=document["object_key"], data=data
            )
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[documents.c.case_id, documents.c.kind],
                    set_={"data": data, "object_key": document["object_key"]},
                )
            )
        for position, message in enumerate(case["messages"][message_start:], message_start):
            connection.execute(
                pg_insert(messages)
                .values(case_id=case_id, id=message["id"], position=position, data=message)
                .on_conflict_do_nothing()
            )
        for position, event in enumerate(case["events"][event_start:], event_start):
            connection.execute(
                pg_insert(events)
                .values(case_id=case_id, position=position, data=event)
                .on_conflict_do_nothing()
            )
        for key, table in snapshots.items():
            if case[key] is None:
                connection.execute(delete(table).where(table.c.case_id == case_id))
            else:
                statement = pg_insert(table).values(case_id=case_id, data=case[key])
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=[table.c.case_id], set_={"data": case[key]}
                    )
                )

    @contextmanager
    def edit(self, case_id, actor, action="case_edit"):
        # Authorize before acquiring a lease without loading messages and documents twice.
        with self.db.engine.connect() as connection:
            visible = connection.execute(
                select(cases.c.id).where(cases.c.id == case_id, self.scope(actor))
            ).scalar_one_or_none()
        if visible is None:
            raise ApplicationError("会话不存在或无权访问", 404)
        resource = "case:" + case_id
        try:
            with self.leases.acquire(resource) as token:
                case = self.get(case_id, actor)
                version, stage = case["version"], case["stage"]
                message_start, event_start = len(case["messages"]), len(case["events"])
                yield case  # Gateway calls operate on this detached snapshot.
                case["updated_at"], case["version"] = now(), version + 1
                with self.db.engine.begin() as connection:
                    self.leases.verify(connection, resource, token)
                    result = connection.execute(
                        update(cases)
                        .where(cases.c.id == case_id, cases.c.version == version)
                        .values(**self.values(case))
                    )
                    if result.rowcount != 1:
                        raise ApplicationError("资料已更新，请刷新后重试", 409, "VERSION_CONFLICT")
                    self.save_children(connection, case, message_start, event_start)
                    audit.record(
                        connection,
                        actor,
                        action,
                        case_id=case_id,
                        evidence={
                            "stage_before": stage,
                            "stage_after": case["stage"],
                            "version_before": version,
                            "version_after": case["version"],
                            "events": [e["action"] for e in case["events"][event_start:]],
                            "quote_id": (case["quote"] or {}).get("id"),
                            "rate_version": (case["quote"] or {}).get("rate_version"),
                            "underwriting_status": (case["underwriting"] or {}).get("status"),
                            "payment_id": (case["payment"] or {}).get("id"),
                            "policy_number": (case["policy"] or {}).get("number"),
                            "handoff_id": (case["handoff"] or {}).get("id"),
                        },
                    )
        except ApplicationError as exc:
            with self.db.engine.begin() as connection:
                audit.record(
                    connection, actor, action, case_id=case_id, outcome=exc.code
                )
            raise

    def issued_history(self, identifier, actor):
        """Look up renewal history within the caller's application scope."""
        with self.db.engine.connect() as connection:
            row = (
                connection.execute(
                    select(cases)
                    .where(
                        self.scope(actor),
                        cases.c.stage == "issued",
                        or_(cases.c.plate == identifier, cases.c.vin == identifier),
                    )
                    .order_by(cases.c.updated_at.desc())
                    .limit(1)
                )
                .mappings()
                .first()
            )
            return self.hydrate(connection, row) if row else None

    def create(self, actor, identifier=""):
        with self.leases.acquire("create:" + actor["id"]):
            with self.db.engine.begin() as connection:
                if identifier:
                    policy = snapshots["policy"]
                    # A completed application is renewal history, even with an open support ticket.
                    issued = select(policy.c.case_id).where(policy.c.case_id == cases.c.id).exists()
                    row = (
                        connection.execute(
                            select(cases)
                            .where(
                                cases.c.owner_id == actor["id"],
                                or_(
                                    cases.c.plate == identifier,
                                    cases.c.vin == identifier,
                                ),
                                ~issued,
                            )
                            .order_by(cases.c.updated_at.desc(), cases.c.id)
                            .limit(1)
                        )
                        .mappings()
                        .first()
                    )
                    if row:
                        return self.hydrate(connection, row)
                return self.insert_case(connection, actor, identifier)

    def insert_case(self, connection, actor, identifier="", *, plan=None, consultation=None):
        """Use the caller's transaction so an advisor confirmation and its application commit together."""
        case = {
            "id": str(uuid4()),
            "owner_id": actor["id"],
            "salesperson_id": actor["salesperson_id"],
            "title": identifier or ("顾问方案投保" if consultation else "新车投保"),
            "stage": "collect",
            "version": 1,
            "created_at": now(),
            "updated_at": now(),
            "vehicle": {},
            "identity": {},
            "plan": plan or {},
            "vehicle_confirmed": False,
            "identity_confirmed": False,
            "plan_confirmed": False,
            "info_confirmed": False,
            "documents": {},
            "messages": [],
            "events": [],
            "renewal": None,
            **{key: None for key in snapshots},
        }
        if identifier:
            case["vehicle"]["vin" if len(identifier) == 17 else "plate"] = identifier
        if consultation:
            case["consultation"] = consultation
            self.event(case, "advisor_plan_adopted", "已带入顾问方案，请核对车辆资料后确认投保方案")
        self.message(
            case,
            "assistant",
            "可用车牌或车架号查询上年方案，也可以上传行驶证正副页补充车辆资料。办理进度会保存在当前申请。",
        )
        connection.execute(insert(cases).values(**self.values(case)))
        self.save_children(connection, case)
        audit.record(
            connection,
            actor,
            "advisor_plan_adopted" if consultation else "case_created",
            case_id=case["id"],
            evidence={"stage_after": "collect", "version_after": 1, **(consultation or {})},
        )
        return case

    @staticmethod
    def message(case, role, content, sources=None):
        case["messages"].append(
            {
                "id": str(uuid4()),
                "role": role,
                "content": content,
                "created_at": now(),
                "sources": sources or [],
            }
        )

    @staticmethod
    def event(case, action, detail):
        case["events"].append({"action": action, "detail": detail, "at": now()})
