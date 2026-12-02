"""One-way, resumable import. Stop the old writer before running; originals remain intact."""

import argparse
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import Settings
from app.infra.database import Database
from app.infra.object_store import ObjectStore
from app.infra.tables import cases, sessions
from app.repositories.cases import CaseRepository


def migrate(source, db, objects, backup_dir):
    source = source.resolve(strict=True)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / (
        "sqlite-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:6] + ".sqlite3"
    )
    with (
        sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original,
        sqlite3.connect(backup) as snapshot,
    ):
        original.backup(snapshot)
    repo = CaseRepository(db)
    imported, skipped, uploaded = 0, 0, 0
    with sqlite3.connect(backup) as old:
        for (raw,) in old.execute("SELECT data FROM cases"):
            case = json.loads(raw)
            with db.engine.connect() as connection:
                exists = connection.execute(
                    select(cases.c.id).where(cases.c.id == case["id"])
                ).scalar_one_or_none()
            if exists:
                skipped += 1
                continue
            for document in case["documents"].values():
                path = Path(document.pop("path")).resolve(strict=True)
                if not path.is_relative_to((source.parent / "uploads").resolve()):
                    raise ValueError("旧材料路径超出 uploads 目录")
                key = f"documents/{case['id']}/{document['id']}{path.suffix}"
                objects.put(key, path.read_bytes(), document["mime"])
                document["object_key"] = key
                uploaded += 1
            with db.engine.begin() as connection:
                connection.execute(insert(cases).values(**repo.values(case)))
                repo.save_children(connection, case)
            imported += 1
        with db.engine.begin() as connection:
            for token, actor, expires in old.execute("SELECT token, actor, expires FROM sessions"):
                connection.execute(
                    pg_insert(sessions)
                    .values(
                        token_hash=token,
                        actor=json.loads(actor),
                        expires_at=datetime.fromisoformat(expires),
                    )
                    .on_conflict_do_nothing()
                )
    return {
        "imported": imported,
        "skipped": skipped,
        "documents": uploaded,
        "backup": str(backup),
    }


if __name__ == "__main__":
    settings = Settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=settings.data_dir / "insurance.sqlite3")
    args = parser.parse_args()
    database, objects = Database(settings), ObjectStore(settings)
    try:
        database.check()
        objects.initialize()
        if args.source.exists():
            print(
                json.dumps(
                    migrate(args.source, database, objects, settings.data_dir / "backups"),
                    ensure_ascii=False,
                )
            )
        else:
            print("No SQLite data to import.")
    finally:
        database.close()
        objects.close()
