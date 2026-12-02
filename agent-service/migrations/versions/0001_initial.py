"""Initial relational motor insurance and versioned RAG schema."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "CREATE TABLE auth_sessions (\n\ttoken_hash VARCHAR(64) NOT NULL, \n\tactor JSONB NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (token_hash)\n)"
    )
    op.execute(
        "CREATE TABLE knowledge_sources (\n\tid VARCHAR(64) NOT NULL, \n\tfilename TEXT NOT NULL, \n\tchecksum VARCHAR(64) NOT NULL, \n\tobject_key TEXT NOT NULL, \n\tactive_revision VARCHAR(64), \n\tupdated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id)\n)"
    )
    op.execute(
        "CREATE TABLE motor_cases (\n\tid VARCHAR(36) NOT NULL, \n\towner_id VARCHAR(100) NOT NULL, \n\tsalesperson_id VARCHAR(100) NOT NULL, \n\ttitle VARCHAR(100) NOT NULL, \n\tstage VARCHAR(30) NOT NULL, \n\tplate VARCHAR(10), \n\tvin VARCHAR(17), \n\tversion INTEGER NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tvehicle JSONB NOT NULL, \n\tidentity JSONB NOT NULL, \n\tplan JSONB NOT NULL, \n\tvehicle_confirmed BOOLEAN NOT NULL, \n\tidentity_confirmed BOOLEAN NOT NULL, \n\tplan_confirmed BOOLEAN NOT NULL, \n\tinfo_confirmed BOOLEAN NOT NULL, \n\tworkflow JSONB NOT NULL, \n\tPRIMARY KEY (id)\n)"
    )
    op.execute("CREATE INDEX ix_motor_cases_salesperson_id ON motor_cases (salesperson_id)")
    op.execute("CREATE INDEX ix_motor_cases_vin ON motor_cases (vin)")
    op.execute("CREATE INDEX ix_motor_cases_stage ON motor_cases (stage)")
    op.execute("CREATE INDEX ix_motor_cases_updated_at ON motor_cases (updated_at)")
    op.execute("CREATE INDEX ix_motor_cases_owner_id ON motor_cases (owner_id)")
    op.execute("CREATE INDEX ix_motor_cases_plate ON motor_cases (plate)")
    op.execute(
        "CREATE TABLE operation_leases (\n\tresource VARCHAR(180) NOT NULL, \n\ttoken VARCHAR(36) NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (resource)\n)"
    )
    op.execute(
        "CREATE TABLE case_documents (\n\tcase_id VARCHAR(36) NOT NULL, \n\tkind VARCHAR(40) NOT NULL, \n\tobject_key TEXT NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id, kind), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE case_events (\n\tcase_id VARCHAR(36) NOT NULL, \n\tposition INTEGER NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id, position), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE case_handoff (\n\tcase_id VARCHAR(36) NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE case_messages (\n\tcase_id VARCHAR(36) NOT NULL, \n\tid VARCHAR(36) NOT NULL, \n\tposition INTEGER NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id, id), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE case_payment (\n\tcase_id VARCHAR(36) NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE case_policy (\n\tcase_id VARCHAR(36) NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE case_quote (\n\tcase_id VARCHAR(36) NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE case_underwriting (\n\tcase_id VARCHAR(36) NOT NULL, \n\tdata JSONB NOT NULL, \n\tPRIMARY KEY (case_id), \n\tFOREIGN KEY(case_id) REFERENCES motor_cases (id) ON DELETE CASCADE\n)"
    )
    op.execute(
        "CREATE TABLE knowledge_revisions (\n\tid VARCHAR(64) NOT NULL, \n\tsource_id VARCHAR(64) NOT NULL, \n\tstatus VARCHAR(20) NOT NULL, \n\tembedding_model TEXT NOT NULL, \n\tparent_count INTEGER NOT NULL, \n\tchild_count INTEGER NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(source_id) REFERENCES knowledge_sources (id)\n)"
    )
    op.execute("CREATE INDEX ix_knowledge_revisions_source_id ON knowledge_revisions (source_id)")
    op.execute(
        "CREATE TABLE knowledge_chunks (\n\tid VARCHAR(64) NOT NULL, \n\trevision_id VARCHAR(64) NOT NULL, \n\tsource_id VARCHAR(64) NOT NULL, \n\tsheet TEXT NOT NULL, \n\trow_number INTEGER NOT NULL, \n\ttext TEXT NOT NULL, \n\tdata JSONB NOT NULL, \n\treviewed BOOLEAN NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(revision_id) REFERENCES knowledge_revisions (id), \n\tFOREIGN KEY(source_id) REFERENCES knowledge_sources (id)\n)"
    )
    op.execute("CREATE INDEX ix_knowledge_chunks_source_id ON knowledge_chunks (source_id)")
    op.execute("CREATE INDEX ix_knowledge_chunks_revision_id ON knowledge_chunks (revision_id)")


def downgrade():
    op.drop_table("knowledge_chunks")
    op.drop_table("knowledge_revisions")
    op.drop_table("case_underwriting")
    op.drop_table("case_quote")
    op.drop_table("case_policy")
    op.drop_table("case_payment")
    op.drop_table("case_messages")
    op.drop_table("case_handoff")
    op.drop_table("case_events")
    op.drop_table("case_documents")
    op.drop_table("operation_leases")
    op.drop_table("motor_cases")
    op.drop_table("knowledge_sources")
    op.drop_table("auth_sessions")
