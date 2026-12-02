from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import insert, select

from app.infra.tables import audit_events

request_id = ContextVar("request_id", default=None)


def record(connection, actor, action, *, case_id=None, outcome="ok", evidence=None):
    """Store structured identifiers and versions. Callers must omit free-text or raw materials."""
    connection.execute(
        insert(audit_events).values(
            id=str(uuid4()),
            case_id=case_id,
            occurred_at=datetime.now(UTC),
            actor_id=actor["id"],
            actor_role=actor["role"],
            action=action,
            outcome=outcome,
            request_id=request_id.get() or str(uuid4()),
            evidence=evidence or {},
        )
    )


def timeline(connection, case_id, limit, offset):
    query = (
        select(audit_events)
        .where(audit_events.c.case_id == case_id)
        .order_by(audit_events.c.occurred_at, audit_events.c.id)
        .limit(limit)
        .offset(offset)
    )
    return [dict(row) for row in connection.execute(query).mappings()]
