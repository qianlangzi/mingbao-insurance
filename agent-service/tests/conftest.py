"""Integration fixtures need no model credentials.

The knowledge index uses deterministic lexical features in a dedicated Milvus
collection. PostgreSQL schemas are isolated per test, MinIO uses a dedicated
bucket, and fake gateway responses replace remote generation and reranking.
"""

import json
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import jieba
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.infra.database import Database
from app.infra.object_store import ObjectStore
from app.main import create_app
from app.rag.embedding import LocalEmbedding
from app.rag.ingestion import IngestionService
from app.rag.repository import KnowledgeRepository
from app.rag.vector_store import VectorStore

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_FIXTURE = ROOT / "tests/fixtures/motor_knowledge.csv"
TEST_COLLECTION = "motor_test_kb_" + uuid4().hex
FAKE_DIMENSION = 512
STOP_WORDS = {"怎么", "什么", "哪些", "需要", "是否", "可以", "如何", "哪天", "几个", "告诉"}


class FakeReranker:
    name = "fake-word-overlap"

    def rank(self, query, candidates):
        words = set(jieba.lcut(query)) - STOP_WORDS
        for entry in candidates:
            overlap = words & set(jieba.lcut(entry["text"]))
            entry["rerank_score"] = round(len(overlap) / max(len(words), 1), 6)
        return sorted(candidates, key=lambda entry: entry["rerank_score"], reverse=True)

    def close(self):
        pass


class FakeGateway:
    def chat(self, messages, **kwargs):
        return json.dumps({"answer": "依据原文回答", "citations": [1], "supported": True})

    def embeddings(self, texts):
        raise AssertionError("fake embedding should be injected")

    def rerank(self, query, texts):
        raise AssertionError("fake reranker should be injected")

    def check(self):
        return True

    def close(self):
        pass


def _test_settings(schema, bucket, data_dir):
    return Settings(
        db_schema=schema,
        data_dir=data_dir,
        minio_bucket=bucket,
        milvus_collection=TEST_COLLECTION,
        provider_mode="demo",
        demo_allowed=True,
        gateway_url="",
        embedding_provider="local",
        embedding_dimension=FAKE_DIMENSION,
        llm_url="http://model.test/v1",
        llm_model="",
        reranker_enabled=False,
        rag_generation="extractive",
        rag_min_score=0.03,
        rag_rerank_threshold=0.0,
    )


@pytest.fixture(scope="session")
def embedding():
    return LocalEmbedding(_test_settings("public", "unused-fixture", ROOT / "data/runtime"))


@pytest.fixture(scope="session")
def reranker():
    return FakeReranker()


@pytest.fixture(scope="session")
def models():
    return FakeGateway()


@pytest.fixture(scope="session")
def test_bucket():
    name = "motor-test-" + uuid4().hex[:12]
    yield name
    store = ObjectStore(replace(Settings(), minio_bucket=name))
    try:
        if store.check():
            for item in store.client.list_objects(name, recursive=True):
                store.remove(item.object_name)
            store.client.remove_bucket(name)
    finally:
        store.close()


@pytest.fixture(scope="session")
def knowledge_seed(embedding, test_bucket):
    """Import the synthetic source once into a collection private to this test run."""
    schema = "testseed" + uuid4().hex[:20]
    config = _test_settings(schema, test_bucket, ROOT / "data/runtime")
    db = Database(config)
    objects = ObjectStore(config)
    vectors = VectorStore(config)
    try:
        with db.engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        db.migrate()
        objects.initialize()
        vectors.initialize()
        result = IngestionService(KnowledgeRepository(db), vectors, embedding, objects).ingest(
            KNOWLEDGE_FIXTURE
        )
        assert result["status"] == "ready", result
        yield schema
        vectors.client.drop_collection(TEST_COLLECTION)
        with db.engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    finally:
        vectors.close()
        objects.close()
        db.close()


@pytest.fixture
def settings(tmp_path, test_bucket, knowledge_seed):
    schema = "test_" + uuid4().hex
    config = _test_settings(schema, test_bucket, tmp_path)
    db = Database(config)
    with db.engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    db.migrate()
    with db.engine.begin() as connection:
        for table in ("knowledge_sources", "knowledge_revisions", "knowledge_chunks"):
            connection.execute(
                text(f'INSERT INTO "{schema}".{table} SELECT * FROM "{knowledge_seed}".{table}')
            )
    yield config
    with db.engine.begin() as connection:
        assert schema.startswith("test_") and len(schema) == 37
        connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    db.close()


@pytest.fixture
def client_factory(settings, embedding, reranker, models):
    with ExitStack() as stack:

        def create(provider=None):
            return stack.enter_context(
                TestClient(create_app(settings, provider, embedding, reranker, models))
            )

        yield create


@pytest.fixture
def client(client_factory):
    return client_factory()
