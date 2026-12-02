import json
from types import SimpleNamespace

from app.agents.llm import interpret


def test_model_proposal_preserves_only_valid_explicit_fields():
    settings = SimpleNamespace(llm_url="configured", llm_model="proposal-test")
    patch = {"coverages": ["third_party"], "start_date": "2027-01-01", "action": "pay"}
    gateway = SimpleNamespace(
        chat=lambda *args, **kwargs: json.dumps({"intent": "plan", "patch": patch})
    )
    result = interpret(settings, "调整三者险", {}, gateway)
    assert result["patch"] == {"coverages": ["third_party"], "start_date": "2027-01-01"}
    patch["third_party_amount"] = "两百万"
    assert interpret(settings, "调整三者险", {}, gateway) is None
