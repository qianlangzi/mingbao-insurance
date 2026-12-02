import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_workflow import login, ok

from app.rag.ingestion import IngestionService, parse_source
from app.rag.retrieval import HybridRetriever


def test_csv_citation_line_tracks_multiline_rows():
    source = '主题,办理说明\n过户,"核对变更\n确认凭证"\n起保,核对生效日\n'.encode()
    entries = list(parse_source(Path("条款.csv"), source))
    assert [entry["row"] for entry in entries] == [2, 4]
    assert entries[0]["fields"]["办理说明"] == "核对变更\n确认凭证"


def test_filtered_entries_do_not_displace_public_lexical_candidates():
    def entry(key, internal):
        return {"chunk_id": key, "fields": {"密级": "内部" if internal else "公开"}}

    internal = [entry(f"internal-{i}", True) for i in range(41)]
    visible = [entry("relevant", False), entry("dense-only", False)]
    hits = [
        {"entity": {"parent_id": "dense-only"}, "distance": 0.91},
        {"entity": {"parent_id": "relevant"}, "distance": 0.90},
    ]
    retriever = HybridRetriever(
        repository=None,
        vectors=SimpleNamespace(search=lambda *args, **kwargs: hits),
        embedding=SimpleNamespace(query=lambda query: [1.0]),
        settings=SimpleNamespace(rag_min_score=0.35),
    )
    retriever.entries = internal + visible
    retriever.bm25 = SimpleNamespace(get_scores=lambda tokens: [10] * 41 + [1, 0])
    retriever.refresh = lambda: ("revision",)
    result = retriever.search("关键词", limit=1)
    assert result[0]["chunk_id"] == "relevant"


def test_semantic_retrieval_provenance_and_filters(client):
    headers = login(client)
    result = ok(
        client.get(
            "/api/v1/knowledge", params={"q": "车子还在还贷款要告诉你银行名字吗"}, headers=headers
        )
    )
    assert any("贷款机构" in item["text"] for item in result["items"][:3])
    assert all(
        item["chunk_id"] and item["revision_id"] and item["file"] and item["row"]
        for item in result["items"]
    )
    assert all(item["score"] > 0 for item in result["items"])
    reviewed = ok(
        client.get(
            "/api/v1/knowledge", params={"q": "交三", "reviewed_only": True}, headers=headers
        )
    )
    assert reviewed["items"] == []
    filtered = ok(
        client.get(
            "/api/v1/knowledge",
            params={"q": "二手过户", "sheet": "motor_knowledge"},
            headers=headers,
        )
    )
    assert filtered["items"] and all(
        item["sheet"] == "motor_knowledge" for item in filtered["items"]
    )


def test_customer_cannot_retrieve_internal_knowledge(client):
    from app.rag.retrieval import is_internal

    headers = login(client)
    result = ok(client.get("/api/v1/knowledge", params={"q": "贷款车第一受益人"}, headers=headers))
    assert all(not is_internal(item) for item in result["items"])
    sales = login(client, role="salesperson")
    result = ok(client.get("/api/v1/knowledge", params={"q": "贷款车第一受益人"}, headers=sales))
    assert any(is_internal(item) for item in result["items"])


@pytest.mark.parametrize("question", ["番茄炒蛋怎么做", "火星有几个卫星", "春节哪天放假"])
def test_no_answer_abstains(client, question, monkeypatch):
    # Semantic recall quality belongs to scripts/evaluate_rag.py with real model
    # credentials. Here we verify the contract: no retrieved evidence -> abstain.
    monkeypatch.setattr(client.app.state.container.knowledge, "search", lambda *a, **k: [])
    response = ok(
        client.post("/api/v1/knowledge/answer", headers=login(client), json={"question": question})
    )
    assert response["answer_mode"] == "abstained"
    assert not response["sources"]


def test_chat_retrieval_does_not_change_plan(client):
    from test_workflow import new_case

    headers = login(client)
    case = new_case(client, headers)
    result = ok(
        client.post(
            f"/api/v1/cases/{case['id']}/messages",
            headers=headers,
            json={"message": "新能源电池信息需要哪些"},
        )
    )
    assert result["case"]["plan"] == case["plan"]
    assert result["case"]["messages"][-1]["sources"]
    assert "电池" in result["reply"] and "[1]" in result["reply"]


def test_indexing_is_idempotent_and_failed_revision_is_not_visible(client, tmp_path, monkeypatch):
    services = client.app.state.container
    path = tmp_path / ("验收资料-" + uuid4().hex + ".md")
    path.write_text("# 验收流程\n车险验收样例：试验字段值为青色。", "utf-8")
    pipeline = IngestionService(
        services.knowledge_repository, services.vectors, services.embedding, services.objects
    )
    first = pipeline.ingest(path)
    source_id = first["source_id"]
    try:
        assert first["status"] == "ready"
        assert pipeline.ingest(path)["status"] == "unchanged"
        original = services.knowledge_repository.active()
        path.write_text("# 验收流程\n车险验收样例：试验字段值为红色。", "utf-8")

        def failure(rows):
            raise ConnectionError("injected indexing failure")

        with monkeypatch.context() as patch:
            patch.setattr(services.vectors, "upsert", failure)
            with pytest.raises(ConnectionError):
                pipeline.ingest(path)
        assert services.knowledge_repository.active() == original
        second = pipeline.ingest(path)
        assert second["revision_id"] != first["revision_id"]
        active = next(s for s in services.knowledge_repository.active() if s["id"] == source_id)
        assert active["active_revision"] == second["revision_id"]
        assert all(
            "青色" not in p["text"]
            for p in services.knowledge_repository.parents([active["active_revision"]])
        )
    finally:
        services.vectors.client.delete(
            services.vectors.name, filter="source_id == " + json.dumps(source_id)
        )
