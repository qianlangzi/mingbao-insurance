"""Persist advisor consultations and business audit evidence."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "advisor_consultations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", JSONB, nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("motor_cases.id"), unique=True),
        sa.Column("selection", JSONB),
    )
    op.create_index(
        "ix_advisor_consultations_owner_created", "advisor_consultations", ["owner_id", "created_at"]
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_id", sa.String(36)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_id", sa.String(100), nullable=False),
        sa.Column("actor_role", sa.String(30), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("outcome", sa.String(60), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
    )
    op.create_index(
        "ix_audit_events_case_time", "audit_events", ["case_id", "occurred_at", "id"]
    )
    op.execute("""
        CREATE FUNCTION reject_audit_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only' USING ERRCODE = '42501';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER audit_events_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation()
    """)


def downgrade():
    op.drop_table("audit_events")
    op.execute("DROP FUNCTION reject_audit_mutation()")
    op.drop_table("advisor_consultations")
