"""Relational storage: case aggregates, append-only history, documents and knowledge."""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

sessions = Table(
    "auth_sessions",
    metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("actor", JSONB, nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

cases = Table(
    "motor_cases",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("owner_id", String(100), nullable=False, index=True),
    Column("salesperson_id", String(100), nullable=False, index=True),
    Column("title", String(100), nullable=False),
    Column("stage", String(30), nullable=False, index=True),
    Column("plate", String(10), index=True),
    Column("vin", String(17), index=True),
    Column("version", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, index=True),
    Column("vehicle", JSONB, nullable=False),
    Column("identity", JSONB, nullable=False),
    Column("plan", JSONB, nullable=False),
    Column("vehicle_confirmed", Boolean, nullable=False),
    Column("identity_confirmed", Boolean, nullable=False),
    Column("plan_confirmed", Boolean, nullable=False),
    Column("info_confirmed", Boolean, nullable=False),
    Column("workflow", JSONB, nullable=False),
)


def case_fk():
    return Column(
        "case_id",
        String(36),
        ForeignKey("motor_cases.id", ondelete="CASCADE"),
        primary_key=True,
    )


documents = Table(
    "case_documents",
    metadata,
    case_fk(),
    Column("kind", String(40), primary_key=True),
    Column("object_key", Text, nullable=False),
    Column("data", JSONB, nullable=False),
)
messages = Table(
    "case_messages",
    metadata,
    case_fk(),
    Column("id", String(36), primary_key=True),
    Column("position", Integer, nullable=False),
    Column("data", JSONB, nullable=False),
)
events = Table(
    "case_events",
    metadata,
    case_fk(),
    Column("position", Integer, primary_key=True),
    Column("data", JSONB, nullable=False),
)

consultations = Table(
    "advisor_consultations",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("owner_id", String(100), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("result", JSONB, nullable=False),
    Column("case_id", String(36), ForeignKey("motor_cases.id"), unique=True),
    Column("selection", JSONB),
)
Index("ix_advisor_consultations_owner_created", consultations.c.owner_id, consultations.c.created_at)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("case_id", String(36)),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor_id", String(100), nullable=False),
    Column("actor_role", String(30), nullable=False),
    Column("action", String(60), nullable=False),
    Column("outcome", String(60), nullable=False),
    Column("request_id", String(36), nullable=False),
    Column("evidence", JSONB, nullable=False),
)
Index("ix_audit_events_case_time", audit_events.c.case_id, audit_events.c.occurred_at, audit_events.c.id)
snapshots = {}
for key in ("quote", "underwriting", "payment", "policy", "handoff"):
    snapshots[key] = Table(
        "case_" + key, metadata, case_fk(), Column("data", JSONB, nullable=False)
    )

leases = Table(
    "operation_leases",
    metadata,
    Column("resource", String(180), primary_key=True),
    Column("token", String(36), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

knowledge_sources = Table(
    "knowledge_sources",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("filename", Text, nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("object_key", Text, nullable=False),
    Column("active_revision", String(64)),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
knowledge_revisions = Table(
    "knowledge_revisions",
    metadata,
    Column("id", String(64), primary_key=True),
    Column(
        "source_id",
        String(64),
        ForeignKey("knowledge_sources.id"),
        nullable=False,
        index=True,
    ),
    Column("status", String(20), nullable=False),
    Column("embedding_model", Text, nullable=False),
    Column("parent_count", Integer, nullable=False),
    Column("child_count", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
knowledge_chunks = Table(
    "knowledge_chunks",
    metadata,
    Column("id", String(64), primary_key=True),
    Column(
        "revision_id",
        String(64),
        ForeignKey("knowledge_revisions.id"),
        nullable=False,
        index=True,
    ),
    Column(
        "source_id",
        String(64),
        ForeignKey("knowledge_sources.id"),
        nullable=False,
        index=True,
    ),
    Column("sheet", Text, nullable=False),
    Column("row_number", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("data", JSONB, nullable=False),
    Column("reviewed", Boolean, nullable=False),
)
