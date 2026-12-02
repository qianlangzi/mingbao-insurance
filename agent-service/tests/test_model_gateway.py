"""Contract tests for the OpenAI-compatible model gateway (no network required)."""

import json
from dataclasses import replace

import httpx
import pytest

from app.core.config import Settings, _collection_name
from app.providers.model_gateway import (
    ModelGateway,
    ModelGatewayError,
    extract_json_object,
)


def gateway(handler, **overrides):
    overrides.setdefault("model_max_retries", 0)
    settings = replace(
        Settings(),
        llm_url="https://model.test/v1",
        llm_key="secret",
        llm_model="chat-model",
        embedding_url="https://model.test/v1",
        embedding_key="secret",
        reranker_key="secret",
        embedding_model="embed-model",
        embedding_dimension=3,
        reranker_enabled=True,
        reranker_url="https://model.test/v1",
        reranker_model="rerank-model",
        rag_generation="llm",
        **overrides,
    )
    return ModelGateway(settings, httpx.Client(transport=httpx.MockTransport(handler)))


def chat_response(content="ok"):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_chat_uses_openai_compatible_contract():
    def handler(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer secret"
        payload = json.loads(request.content)
        assert payload["model"] == "chat-model"
        assert payload["temperature"] == 0
        assert payload["response_format"] == {"type": "json_object"}
        return chat_response('{"ok":true}')

    instance = gateway(handler)
    try:
        assert instance.chat([{"role": "user", "content": "你好"}]) == '{"ok":true}'
    finally:
        instance.close()


def test_retries_rate_limited_request():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, json={}) if len(calls) == 1 else chat_response()

    instance = gateway(handler, model_max_retries=1, model_retry_backoff=0)
    try:
        assert instance.chat([{"role": "user", "content": "你好"}]) == "ok"
        assert len(calls) == 2
    finally:
        instance.close()


def test_embeddings_reject_wrong_dimension():
    def handler(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 2]}]})

    instance = gateway(handler)
    try:
        with pytest.raises(ModelGatewayError, match="维度"):
            instance.embeddings(["文本"])
    finally:
        instance.close()


def test_embeddings_preserves_input_order():
    def handler(request):
        payload = json.loads(request.content)
        assert payload["input"] == ["甲", "乙"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0, 1, 0]},
                    {"index": 0, "embedding": [1, 0, 0]},
                ]
            },
        )

    instance = gateway(handler)
    try:
        assert instance.embeddings(["甲", "乙"]) == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    finally:
        instance.close()


def test_rerank_maps_scores_by_document_index():
    def handler(request):
        assert request.url.path == "/v1/rerank"
        payload = json.loads(request.content)
        assert payload["documents"] == ["交强险", "商业险"]
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.1},
                ]
            },
        )

    instance = gateway(handler)
    try:
        assert instance.rerank("车险", ["交强险", "商业险"]) == [0.1, 0.9]
    finally:
        instance.close()


@pytest.mark.parametrize("status", [200, 404, 405])
def test_check_tolerates_gateways_without_models_route(status):
    instance = gateway(lambda request: httpx.Response(status, json={}))
    try:
        assert instance.check() is True
    finally:
        instance.close()


def test_check_reports_service_outage():
    def handler(request):
        raise httpx.ConnectError("down")

    instance = gateway(handler)
    try:
        assert instance.check() is False
    finally:
        instance.close()


def test_timeout_is_translated_to_gateway_error():
    def handler(request):
        raise httpx.ReadTimeout("slow")

    instance = gateway(handler)
    try:
        with pytest.raises(ModelGatewayError, match="超时"):
            instance.chat([{"role": "user", "content": "你好"}])
    finally:
        instance.close()


@pytest.mark.parametrize(
    "value",
    [
        '{"a":1}',
        '```json\n{"a":1}\n```',
        '模型说明：{"a":1} 以上',
    ],
)
def test_extract_json_object_accepts_common_model_formats(value):
    assert extract_json_object(value) == {"a": 1}


@pytest.mark.parametrize("value", ["", "没有 JSON", "```json\n[1,2]\n```"])
def test_extract_json_object_rejects_non_objects(value):
    with pytest.raises(ValueError):
        extract_json_object(value)


def test_invalid_knowledge_concurrency_is_rejected():
    with pytest.raises(ValueError, match="KNOWLEDGE_MAX_CONCURRENCY"):
        gateway(lambda request: httpx.Response(200), knowledge_max_concurrency=0)


def test_collection_name_isolates_each_embedding_space():
    first = _collection_name("BAAI/bge-m3", 1024)
    assert first == "motor_kb_baai_bge_m3_1024"
    assert first != _collection_name("BAAI/bge-m3", 1536)
    assert first != _collection_name("text-embedding-3-small", 1024)
