import json
from dataclasses import replace

import pytest

from app.core.config import Settings
from app.core.exceptions import ApplicationError
from app.providers.model_gateway import ModelGatewayError
from app.rag.generation import GroundedAnswer


class StubGateway:
    def __init__(self, payload, fenced=False):
        self.payload = payload
        self.fenced = fenced

    def chat(self, messages, **kwargs):
        content = json.dumps(self.payload, ensure_ascii=False)
        return f"```json\n{content}\n```" if self.fenced else content

    def check(self):
        return True

    def close(self):
        pass


class FailingGateway(StubGateway):
    def chat(self, messages, **kwargs):
        raise ModelGatewayError("service down")


def generator(payload, fenced=False):
    settings = replace(
        Settings(),
        rag_generation="llm",
        llm_url="https://model.test/v1",
        llm_model="test",
    )
    return GroundedAnswer(settings, StubGateway(payload, fenced))


@pytest.mark.parametrize(
    "payload",
    [
        {"answer": "答案 [99]", "supported": True, "citations": [99]},
        {"answer": "答案 [2]", "supported": True, "citations": [1]},
        {"answer": "答案", "supported": True, "citations": []},
        {"answer": "答案", "supported": True, "citations": [True]},
    ],
)
def test_invalid_model_citation_is_rejected(payload):
    instance = generator(payload)
    try:
        with pytest.raises(ApplicationError, match="生成失败"):
            instance.generate("问题", [{"text": "唯一依据"}])
    finally:
        instance.close()


def test_citation_formatting_uses_only_validated_ids():
    instance = generator({"answer": "基于原文的答案", "supported": True, "citations": [1]})
    try:
        assert instance.generate("问题", [{"text": "唯一依据"}]).endswith("[1]")
    finally:
        instance.close()


def test_fenced_json_from_third_party_model_is_accepted():
    instance = generator({"answer": "带围栏的答案", "supported": True, "citations": [1]}, True)
    try:
        assert instance.generate("问题", [{"text": "唯一依据"}]).endswith("[1]")
    finally:
        instance.close()


def test_unsupported_answer_abstains():
    instance = generator({"answer": "资料不足", "supported": False, "citations": []})
    try:
        assert instance.generate("问题", [{"text": "唯一依据"}]) is None
    finally:
        instance.close()


def _llm_settings(**overrides):
    return replace(
        Settings(),
        rag_generation="llm",
        llm_url="https://model.test/v1",
        llm_model="test",
        **overrides,
    )


def _sources():
    return [
        {"text": "原文依据", "reviewed": True, "file": "kb.xlsx", "sheet": "规则", "row": 3}
    ]


def test_generation_outage_falls_back_to_extractive():
    instance = GroundedAnswer(
        _llm_settings(rag_fallback_extractive=True), FailingGateway({})
    )
    try:
        result = instance.answer("问题", _sources())
        assert result["answer_mode"] == "extractive"
        assert result["fallback"] is True
        assert "原文依据 [1]" in result["answer"]
    finally:
        instance.close()


def test_fallback_can_be_disabled():
    instance = GroundedAnswer(
        _llm_settings(rag_fallback_extractive=False), FailingGateway({})
    )
    try:
        with pytest.raises(ApplicationError, match="生成失败"):
            instance.answer("问题", _sources())
    finally:
        instance.close()
