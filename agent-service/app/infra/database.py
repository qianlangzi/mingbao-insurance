from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]


class Database:
    def __init__(self, settings):
        self.schema = settings.db_schema
        self.alembic = Config(str(ROOT / "alembic.ini"))
        self.alembic.set_main_option("script_location", str(ROOT / "migrations"))
        self.expected_revision = ScriptDirectory.from_config(self.alembic).get_current_head()
        self.engine = create_engine(
            settings.database_url,
            pool_size=8,
            max_overflow=8,
            pool_pre_ping=True,
            pool_recycle=1800,
            connect_args={
                "connect_timeout": 5,
                "options": f"-csearch_path={self.schema}",
            },
            execution_options={"schema_translate_map": {None: self.schema}},
        )

    def check(self):
        with self.engine.connect() as connection:
            revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        if revision != self.expected_revision:
            raise RuntimeError(f"数据库版本 {revision}，应用需要 {self.expected_revision}。请先执行迁移")
        return revision

    def migrate(self):
        with self.engine.begin() as connection:
            self.alembic.attributes.update(connection=connection, schema=self.schema)
            try:
                command.upgrade(self.alembic, "head")
            finally:
                self.alembic.attributes.clear()

    def close(self):
        self.engine.dispose()
