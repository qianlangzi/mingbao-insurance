"""Idempotent, versioned source import into MinIO, PostgreSQL and Milvus."""

import argparse
import json
import re
from pathlib import Path

from app.core.config import Settings
from app.infra.database import Database
from app.infra.object_store import ObjectStore
from app.rag.embedding import build_embedding
from app.rag.ingestion import IngestionService
from app.rag.repository import KnowledgeRepository
from app.rag.vector_store import VectorStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, help="待导入的 .xlsx、.csv、.md 或 .txt 文件")
    parser.add_argument("--reviewed-sha256", help="业务审核记录中的文件 SHA-256")
    parser.add_argument("--reviewer", help="业务审核人的账号标识")
    args = parser.parse_args()
    approval = None
    if args.reviewed_sha256 or args.reviewer:
        if not (
            re.fullmatch(r"[0-9a-f]{64}", args.reviewed_sha256 or "")
            and re.fullmatch(r"[A-Za-z0-9_:.@-]{1,100}", args.reviewer or "")
        ):
            parser.error("--reviewed-sha256 与 --reviewer 需成对提供")
        approval = {"checksum": args.reviewed_sha256, "reviewer": args.reviewer}
    settings = Settings()
    source = args.source
    if source is None:
        if settings.embedding_provider != "local":
            parser.error("远程模型环境请通过 --source 指定获得授权的知识资料")
        source = Path(__file__).resolve().parents[1] / "tests/fixtures/motor_knowledge.csv"
    db, objects, vectors = (
        Database(settings),
        ObjectStore(settings),
        VectorStore(settings),
    )
    embedding = build_embedding(settings)
    try:
        db.check()
        objects.initialize()
        vectors.initialize()
        result = IngestionService(KnowledgeRepository(db), vectors, embedding, objects).ingest(
            source, approval=approval
        )
        print(json.dumps(result, ensure_ascii=False))
    finally:
        embedding.close()
        db.close()
        objects.close()
        vectors.close()


if __name__ == "__main__":
    main()
