from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import insert, select, update

from app.core.exceptions import ApplicationError
from app.domain.rules import validate
from app.infra.tables import cases, consultations, knowledge_chunks
from app.models import PlanInput
from app.repositories import audit

CITATION_KEYS = ("chunk_id", "source_id", "revision_id", "file", "sheet", "row", "reviewed")


class AdvisorService:
    def __init__(self, repo, graph, *, allow_unreviewed=False):
        self.repo = repo
        self.graph = graph
        self.allow_unreviewed = allow_unreviewed

    @staticmethod
    def owned(actor):
        return select(consultations).where(consultations.c.owner_id == actor["id"])

    @staticmethod
    def present(row):
        return {**row["result"], "id": row["id"], "case_id": row["case_id"]}

    def recent(self, actor):
        query = self.owned(actor).order_by(consultations.c.created_at.desc()).limit(20)
        with self.repo.db.engine.connect() as connection:
            return [self.present(row) for row in connection.execute(query).mappings()]

    def evidence(self, actor, consultation_id, chunk_id):
        query = self.owned(actor).where(consultations.c.id == consultation_id)
        with self.repo.db.engine.connect() as connection:
            row = connection.execute(query).mappings().one_or_none()
            citation = next(
                (source for source in row["result"]["sources"] if source["chunk_id"] == chunk_id),
                None,
            ) if row else None
            if citation is None:
                raise ApplicationError("引用原文不存在或无权访问", 404)
            text = connection.execute(
                select(knowledge_chunks.c.text).where(
                    knowledge_chunks.c.id == chunk_id,
                    knowledge_chunks.c.revision_id == citation["revision_id"],
                )
            ).scalar_one_or_none()
            if text is None:
                raise ApplicationError("引用版本的原文已归档", 404)
            return {**citation, "text": text}

    def consult(self, actor, data):
        result = self.graph.invoke(
            {
                **data.model_dump(),
                "include_internal": actor["role"] == "salesperson",
                "reviewed_only": not self.allow_unreviewed,
            }
        )["result"]
        # Save enough to recover citations without copying the complete indexed text or scores.
        result["sources"] = [
            {key: source[key] for key in CITATION_KEYS if key in source}
            for source in result["sources"]
        ]
        row = {
            "id": str(uuid4()),
            "owner_id": actor["id"],
            "created_at": datetime.now(UTC),
            "result": {"intent": data.intent, **result},
            "case_id": None,
        }
        with self.repo.db.engine.begin() as connection:
            connection.execute(insert(consultations).values(**row))
            audit.record(
                connection,
                actor,
                "advisor_consulted",
                evidence={
                    "consultation_id": row["id"],
                    "intent": data.intent,
                    "answer_mode": result["answer_mode"],
                    "sources": result["sources"],
                },
            )
        return self.present(row)

    def apply(self, actor, consultation_id, data):
        query = self.owned(actor).where(consultations.c.id == consultation_id).with_for_update()
        selection = data.model_dump(mode="json")
        # The locked consultation owns the idempotency key and the database transaction.
        with self.repo.db.engine.begin() as connection:
            row = connection.execute(query).mappings().one_or_none()
            if row is None:
                raise ApplicationError("咨询记录不存在或无权访问", 404)
            if row["case_id"]:
                if row["selection"] != selection:
                    raise ApplicationError("已生成申请，请在原申请内修改方案", 409, "ALREADY_APPLIED")
                case = connection.execute(select(cases).where(cases.c.id == row["case_id"]))
                return self.repo.hydrate(connection, case.mappings().one())

            option = next(
                (
                    option
                    for option in row["result"].get("options", [])
                    if option["id"] == data.option_id
                ),
                None,
            )
            if not option or option["insurer"] not in (None, data.insurer):
                raise ApplicationError("该方案不在本次咨询结果内", 422, "INVALID_ADVISOR_OPTION")
            plan = validate(
                PlanInput,
                {
                    "insurer": data.insurer,
                    "coverages": option["coverages"],
                    "third_party_amount": option["third_party_amount"],
                    "start_date": data.start_date,
                },
            )
            sources = []
            if data.evidence_id:
                evidence = connection.execute(
                    self.owned(actor).where(consultations.c.id == str(data.evidence_id))
                ).mappings().one_or_none()
                if evidence is None or evidence["result"]["intent"] != "clause":
                    raise ApplicationError("条款咨询记录不存在或无权访问", 404)
                sources = evidence["result"]["sources"]
            case = self.repo.insert_case(
                connection,
                actor,
                plan=plan,
                consultation={
                    "consultation_id": row["id"],
                    "option_id": data.option_id,
                    "catalog_version": option["catalog_version"],
                    "evidence_id": selection["evidence_id"],
                    "sources": sources,
                },
            )
            connection.execute(
                update(consultations)
                .where(consultations.c.id == row["id"])
                .values(case_id=case["id"], selection=selection)
            )
            return case
