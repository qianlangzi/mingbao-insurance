"""Run a reproducible RAG regression against isolated fixtures or a configured live index."""

import argparse
import json
import sys
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import Settings
from app.infra.database import Database
from app.infra.object_store import ObjectStore
from app.rag.embedding import build_embedding
from app.rag.generation import GroundedAnswer
from app.rag.ingestion import IngestionService, digest
from app.rag.repository import KnowledgeRepository
from app.rag.reranking import HttpReranker
from app.rag.retrieval import HybridRetriever
from app.rag.vector_store import VectorStore

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
TOP_K = 3


def offline_settings():
    run_id = uuid4().hex[:12]
    return Settings(
        db_schema=f"rag_eval_{run_id}",
        minio_bucket=f"rag-eval-{run_id}",
        milvus_collection=f"rag_eval_{run_id}",
        embedding_provider="local",
        embedding_dimension=512,
        embedding_url="",
        embedding_key="",
        llm_url="",
        llm_key="",
        llm_model="",
        provider_mode="native",
        demo_allowed=False,
        auth_tokens="",
        payment_mode="disabled",
        rag_generation="extractive",
        reranker_enabled=False,
        rag_min_score=0.15,
    )


def build_retriever(stack, settings, offline):
    db = Database(settings)
    stack.callback(db.close)
    if offline:
        with db.engine.begin() as connection:
            connection.execute(CreateSchema(settings.db_schema))

        def drop_schema():
            with db.engine.begin() as connection:
                connection.execute(DropSchema(settings.db_schema, cascade=True, if_exists=True))

        stack.callback(drop_schema)
        db.migrate()
    db.check()
    repo = KnowledgeRepository(db)

    vectors = VectorStore(settings)
    stack.callback(vectors.close)
    if offline:

        def drop_collection():
            if vectors.client.has_collection(vectors.name):
                vectors.client.drop_collection(vectors.name)

        stack.callback(drop_collection)
    vectors.initialize(create=offline)

    embedding = build_embedding(settings)
    stack.callback(embedding.close)
    reranker = HttpReranker(settings) if settings.reranker_enabled else None
    if reranker:
        stack.callback(reranker.close)
    return HybridRetriever(repo, vectors, embedding, settings, reranker)


def seed_fixture(stack, retriever, settings):
    objects = ObjectStore(settings)
    stack.callback(objects.close)

    def remove_bucket():
        if objects.check():
            for item in objects.client.list_objects(objects.bucket, recursive=True):
                objects.remove(item.object_name)
            objects.client.remove_bucket(objects.bucket)

    stack.callback(remove_bucket)
    objects.initialize()
    source = FIXTURES / "motor_knowledge.csv"
    contents = source.read_bytes()
    IngestionService(retriever.repo, retriever.vectors, retriever.embedding, objects).ingest(
        source, approval={"checksum": digest(contents), "reviewer": "offline-evaluation"}
    )
    if objects.read(retriever.repo.active()[0]["object_key"]) != contents:
        raise RuntimeError("MinIO 原文与评测资料不一致")


def evaluate_sample(retriever, generator, sample, source_id):
    started = perf_counter()
    hits = retriever.search(
        sample["question"],
        TOP_K,
        include_internal=sample.get("include_internal", False),
        reviewed_only=generator is not None,
        source_id=source_id,
    )
    latency_ms = round((perf_counter() - started) * 1000, 2)
    expected = set(sample["expected_ids"])
    found = {hit["id"] for hit in hits}
    passed = (bool(expected & found) if expected else not found) and not (
        set(sample.get("blocked_ids", ())) & found
    )
    answer_mode = None
    if generator:
        answer = generator.answer(sample["question"], hits)
        answer_mode = answer["answer_mode"]
        if expected:
            cited = [hit for hit in answer["sources"] if hit["id"] in expected]
            passed = (
                passed
                and answer_mode == "extractive"
                and any(
                    hit["text"] in answer["answer"]
                    and f"{hit['file']} · {hit['sheet']} · 第 {hit['row']} 行" in answer["answer"]
                    and hit["revision_id"]
                    for hit in cited
                )
            )
        else:
            passed = passed and answer_mode == "abstained" and not answer["sources"]

    return {
        **sample,
        "passed": passed,
        "latency_ms": latency_ms,
        "answer_mode": answer_mode,
        "hits": [
            {key: hit[key] for key in ("id", "source_id", "score", "rerank_score") if key in hit}
            for hit in hits
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("offline", "live"), default="live")
    parser.add_argument("--samples", type=Path, help="可选题集 JSON，沿用内置字段")
    parser.add_argument("--source-id", help="实时评测时限定知识来源，避免同名工作表与行号混淆")
    parser.add_argument("--output", help="报告路径，传入 - 时仅在标准输出打印 JSON")
    args = parser.parse_args()
    offline = args.profile == "offline"
    settings = offline_settings() if offline else Settings()
    if not offline and settings.embedding_provider != "http":
        parser.error("实时评测需要 EMBEDDING_PROVIDER=http 与远程模型配置")
    default_samples = FIXTURES / ("rag_eval_offline.json" if offline else "rag_eval.json")
    sample_file = args.samples or default_samples
    sample_bytes = sample_file.read_bytes()
    samples = json.loads(sample_bytes)
    if not isinstance(samples, list) or not samples:
        parser.error("题集必须是非空数组")

    with ExitStack() as stack:
        retriever = build_retriever(stack, settings, offline)
        generator = None
        if offline:
            seed_fixture(stack, retriever, settings)
            generator = GroundedAnswer(settings)
            stack.callback(generator.close)
        revisions = [
            {
                "source_id": entry["id"],
                "revision_id": entry["active_revision"],
                "sha256": entry["checksum"],
            }
            for entry in retriever.repo.active()
            if not args.source_id or entry["id"] == args.source_id
        ]
        if not revisions:
            parser.error("当前索引没有匹配的活动版本，请先导入知识")
        results = [
            evaluate_sample(retriever, generator, sample, args.source_id) for sample in samples
        ]

    answerable = [item for item in results if item["expected_ids"]]
    unanswerable = [item for item in results if not item["expected_ids"]]
    passed = sum(item["passed"] for item in results)
    report = {
        "profile": args.profile,
        "passed": passed,
        "total": len(results),
        "answerable_passed": sum(item["passed"] for item in answerable),
        "answerable_total": len(answerable),
        "abstention_passed": sum(item["passed"] for item in unanswerable),
        "abstention_total": len(unanswerable),
        "median_retrieval_latency_ms": median(item["latency_ms"] for item in results),
        "top_k": TOP_K,
        "sample_set": sample_file.name,
        "sample_sha256": digest(sample_bytes),
        "embedding_provider": settings.embedding_provider,
        "embedding_model": settings.embedding_model,
        "embedding_dimension": settings.embedding_dimension,
        "reranker": settings.reranker_display,
        "strategy": settings.strategy,
        "rag_min_score": settings.rag_min_score,
        "rag_rerank_threshold": settings.rag_rerank_threshold,
        "revisions": revisions,
        "results": results,
    }
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output == "-":
        print(encoded)
    else:
        filename = "rag-evaluation-offline.json" if offline else "rag-evaluation.json"
        output = Path(args.output) if args.output else ROOT.parent / "output" / filename
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(encoded + "\n", "utf-8")
        for result in results:
            print(f"{'PASS' if result['passed'] else 'FAIL'} {result['question']}", file=sys.stderr)
        print(f"{passed}/{len(results)} {output}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
