"""Demo boundaries: nothing fake may be served without an explicit switch."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.api.system import config
from app.core.config import Settings
from app.core.exceptions import ApplicationError
from app.models import LoginInput, PaymentInput
from app.repositories.auth import AuthRepository


class StubKnowledge:
    entries = []

    def status(self):
        return {"strategy": "dense_bm25_rrf"}


class StubServices:
    def __init__(self, demo_allowed, mode="demo"):
        self.settings = SimpleNamespace(
            demo_allowed=demo_allowed,
            llm_url="",
            llm_model="",
            ocr_enabled=False,
            ocr_model="",
            payment_mode="demo" if mode == "demo" else "offline",
        )
        self.provider = SimpleNamespace(
            mode=mode, demo_plates=["沪A12345", "粤B12345"]
        )
        self.knowledge = StubKnowledge()
        self.auth = SimpleNamespace(login=lambda *a, **k: {"token": "t"})
        self.payments = SimpleNamespace(complete_demo_payment=lambda *a, **k: {})


def test_demo_mode_requires_explicit_switch():
    with pytest.raises(ValueError, match="DEMO_ALLOWED"):
        replace(Settings(), provider_mode="demo", demo_allowed=False)


def test_http_mode_is_allowed_without_demo_switch():
    settings = replace(
        Settings(),
        provider_mode="http",
        demo_allowed=False,
        gateway_url="https://gateway.example.com",
    )
    assert settings.provider_mode == "http"


def test_native_provider_cannot_enable_demo_controls():
    with pytest.raises(ValueError, match="DEMO_ALLOWED"):
        replace(Settings(), provider_mode="native", demo_allowed=True)


def test_native_provider_cannot_advertise_gateway_payments():
    with pytest.raises(ValueError, match="PROVIDER_MODE=http"):
        replace(
            Settings(),
            provider_mode="native",
            demo_allowed=False,
            payment_mode="gateway",
            gateway_url="https://gateway.example.com",
        )


def test_auth_token_map_rejects_invalid_json():
    with pytest.raises(ValueError, match="AUTH_TOKENS"):
        _ = replace(Settings(), auth_tokens="{not json").auth_tokens_map


def test_auth_token_map_validates_identity():
    with pytest.raises(ValueError, match="AUTH_TOKENS"):
        _ = replace(Settings(), auth_tokens='{"t":{"role":"admin"}}').auth_tokens_map


def test_auth_token_map_accepts_valid_identity():
    settings = replace(
        Settings(),
        auth_tokens='{"secret":{"role":"customer","salesperson_id":"S001","name":"张三"}}',
    )
    assert settings.auth_tokens_map["secret"]["salesperson_id"] == "S001"


def test_token_login_fails_closed_without_tokens():
    with pytest.raises(ApplicationError, match="未配置访问令牌"):
        AuthRepository(None, {}).login_with_token("anything")


def test_token_login_rejects_unknown_token():
    repo = AuthRepository(
        None, {"known": {"role": "customer", "salesperson_id": "S001"}}
    )
    with pytest.raises(ApplicationError, match="访问令牌无效"):
        repo.login_with_token("unknown")


def test_config_endpoint_disables_demo_for_http_provider():
    result = config(StubServices(demo_allowed=False, mode="http"))
    assert result["demo"] is False
    assert result["auth_mode"] == "token"
    assert result["demo_allowed"] is False
    assert result["demo_plates"] == []


def test_config_endpoint_reports_demo_when_explicitly_allowed():
    result = config(StubServices(demo_allowed=True, mode="demo"))
    assert result["demo"] is True
    assert result["auth_mode"] == "demo"
    assert result["demo_plates"] == ["沪A12345", "粤B12345"]


def test_demo_login_endpoint_is_closed_without_switch():
    from app.api.auth import login

    with pytest.raises(ApplicationError) as exc:
        login(LoginInput(role="customer", salesperson_id="S001"), StubServices(False))
    assert exc.value.status_code == 404


def test_demo_login_requires_demo_provider():
    from app.api.auth import login

    with pytest.raises(ApplicationError) as exc:
        login(LoginInput(role="customer", salesperson_id="S001"), StubServices(True, "http"))
    assert exc.value.status_code == 404


def test_demo_session_stops_working_in_business_mode(client):
    auth = client.app.state.container.auth
    demo = auth.login("customer", "S001")
    business = AuthRepository(
        auth.db,
        {"configured-token": {"id": "customer-1", "role": "customer", "salesperson_id": "S001"}},
    )
    assert auth.actor(demo["token"]) == demo["user"]
    with pytest.raises(ApplicationError) as exc:
        business.actor(demo["token"])
    assert exc.value.status_code == 401

    session = business.login_with_token("configured-token")
    assert business.actor(session["token"]) == session["user"]


def test_demo_payment_endpoint_is_closed_without_switch():
    from app.api.workflow import demo_pay

    with pytest.raises(ApplicationError) as exc:
        demo_pay("case-1", PaymentInput(token="t" * 20), actor={}, services=StubServices(False))
    assert exc.value.status_code == 404
