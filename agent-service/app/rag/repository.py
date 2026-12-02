from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.infra.tables import knowledge_chunks as chunks
from app.infra.tables import knowledge_revisions as revisions
from app.infra.tables import knowledge_sources as sources
from app.repositories import audit


class KnowledgeRepository:
    def __init__(self, database):
        self.db = database

    def active(self):
        with self.db.engine.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(
                    select(sources).where(sources.c.active_revision.is_not(None))
                ).mappings()
            ]

    def parents(self, revision_ids):
        with self.db.engine.connect() as connection:
            rows = connection.execute(
                select(chunks).where(chunks.c.revision_id.in_(revision_ids))
            ).mappings()
            return [
                {
                    **row["data"],
                    "chunk_id": row["id"],
                    "source_id": row["source_id"],
                    "revision_id": row["revision_id"],
                }
                for row in rows
            ]

    def begin_revision(self, source, revision, parents):
        with self.db.engine.begin() as connection:
            connection.execute(insert(sources).values(**source).on_conflict_do_nothing())
            statement = insert(revisions).values(**revision)
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[revisions.c.id], set_={"status": "indexing"}
                )
            )
            for parent in parents:
                statement = insert(chunks).values(**parent)
                connection.execute(statement.on_conflict_do_nothing())

    def activate(self, source_id, revision_id, checksum, object_key, *, approval=None):
        with self.db.engine.begin() as connection:
            connection.execute(
                update(revisions).where(revisions.c.id == revision_id).values(status="ready")
            )
            connection.execute(
                update(sources)
                .where(sources.c.id == source_id)
                .values(
                    active_revision=revision_id,
                    checksum=checksum,
                    object_key=object_key,
                    updated_at=datetime.now(UTC),
                )
            )
            if approval:
                audit.record(
                    connection,
                    {"id": approval["reviewer"], "role": "knowledge_reviewer"},
                    "knowledge_published",
                    evidence={"source_id": source_id, "revision_id": revision_id, "checksum": checksum},
                )

    def failed(self, revision_id):
        with self.db.engine.begin() as connection:
            connection.execute(
                update(revisions).where(revisions.c.id == revision_id).values(status="failed")
            )
