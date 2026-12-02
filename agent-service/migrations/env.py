from alembic import context

from app.core.config import Settings
from app.infra.database import Database
from app.infra.tables import metadata

config = context.config


def migrate(connection, schema):
    context.configure(connection=connection, target_metadata=metadata, version_table_schema=schema)
    with context.begin_transaction():
        context.run_migrations()


if "connection" in config.attributes:
    migrate(config.attributes["connection"], config.attributes.get("schema", "public"))
else:
    database = Database(Settings())
    try:
        with database.engine.connect() as connection:
            migrate(connection, database.schema)
    finally:
        database.close()
