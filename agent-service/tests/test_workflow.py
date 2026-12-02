import io
from datetime import timedelta

import pytest
from PIL import Image
from sqlalchemy import insert

from app.infra.tables import messages
from app.models import today
from app.providers import DemoProvider, sample_identity, sample_vehicle


def login(client, role="customer", salesperson="S001"):
    response = client.post("/api/v1/auth/demo", json={"role": role, "salesperson_id": salesperson})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def new_case(client, headers, plate="沪A12345"):
    return ok(client.post("/api/v1/cases", headers=headers, json={"identifier": plate}))


def image_bytes():
    out = io.BytesIO()
    Image.new("RGB", (240, 160), "white").save(out, format="PNG")
    return out.getvalue()


def upload(client, headers, case, kind):
    return ok(
        client.post(
            f"/api/v1/cases/{case['id']}/documents",
            headers=headers,
            data={"kind": kind},
            files={"file": ("demo.png", image_bytes(), "image/png")},
        )
    )


def action(client, headers, case, name, **kwargs):
    return client.post(
        f"/api/v1/cases/{case['id']}/actions",
        headers=headers,
        json={"action": name, **kwargs},
    )


def plan():
    return {
        "insurer": "平安",
        "coverages": ["compulsory", "third_party", "damage"],
        "third_party_amount": 2000000,
        "damage_amount": 120000,
        "start_date": (today() + timedelta(days=1)).isoformat(),
    }


def vehicle_ready(client, headers, renewal=False):
    case = new_case(client, headers)
    if renewal:
        case = ok(
            client.post(
                f"/api/v1/cases/{case['id']}/renewal",
                headers=headers,
                json={"identifier": "沪A12345"},
            )
        )
    else:
        case = upload(client, headers, case, "license_front")
        case = upload(client, headers, case, "license_back")
    return ok(
        client.put(f"/api/v1/cases/{case['id']}/vehicle", headers=headers, json=case["vehicle"])
    )


def ready(client, headers, renewal=False):
    case = vehicle_ready(client, headers, renewal)
    case = ok(client.put(f"/api/v1/cases/{case['id']}/plan", headers=headers, json=plan()))
    case = ok(action(client, headers, case, "confirm_plan", reviewed=True))
    case = upload(client, headers, case, "id_front")
    case = upload(client, headers, case, "id_back")
    case = ok(
        client.put(
            f"/api/v1/cases/{case['id']}/identity",
            headers=headers,
            json=sample_identity(),
        )
    )
    return ok(action(client, headers, case, "confirm_info", reviewed=True))


@pytest.mark.parametrize("renewal", [False, True])
def test_end_to_end_and_idempotent_payment(client, renewal):
    headers = login(client)
    case = ready(client, headers, renewal)
    case = ok(action(client, headers, case, "quote"))
    assert case["stage"] == "payment"
    quote = case["quote"]
    assert quote["total_cents"] == sum(i["premium_cents"] for i in quote["items"])
    assert quote["demo"] is True
    case = ok(action(client, headers, case, "create_payment"))
    again = ok(action(client, headers, case, "create_payment"))
    assert again["payment"]["id"] == case["payment"]["id"]
    assert action(client, headers, case, "verify_payment").status_code == 409
    assert (
        client.post(
            f"/api/v1/demo/cases/{case['id']}/pay",
            headers=headers,
            json={"token": "wrong" * 10},
        ).status_code
        == 403
    )
    case = ok(
        client.post(
            f"/api/v1/demo/cases/{case['id']}/pay",
            headers=headers,
            json={"token": case["payment"]["token"]},
        )
    )
    assert case["stage"] == "payment"
    issued = ok(action(client, headers, case, "verify_payment"))
    assert issued["stage"] == "issued"
    assert issued["policy"]["number"].startswith("DEMO-")
    assert issued["policy"]["quote"] == quote
    duplicate = ok(action(client, headers, case, "verify_payment"))
    assert duplicate["policy"] == issued["policy"]
    assert action(client, headers, case, "reopen_plan").status_code == 409
    assert client.get(f"/api/v1/cases/{case['id']}/policy", headers=headers).status_code == 200

    next_application = new_case(client, headers)
    assert next_application["id"] != issued["id"]
    assert next_application["stage"] == "collect"
    assert new_case(client, headers)["id"] == next_application["id"]


def test_case_read_uses_one_snapshot_when_a_message_is_committed(client, monkeypatch):
    headers = login(client)
    case = new_case(client, headers)
    repo = client.app.state.container.cases
    hydrate = repo.hydrate

    def write_before_hydration(connection, row):
        with repo.db.engine.begin() as writer:
            writer.execute(
                insert(messages).values(
                    case_id=case["id"],
                    id="concurrent-message",
                    position=len(case["messages"]),
                    data={"content": "并发写入的新消息"},
                )
            )
        return hydrate(connection, row)

    monkeypatch.setattr(repo, "hydrate", write_before_hydration)
    snapshot = ok(client.get(f"/api/v1/cases/{case['id']}", headers=headers))
    assert snapshot["messages"] == case["messages"]


def test_inspection_and_rejection(client):
    headers = login(client)
    case = ready(client, headers)
    case = ok(action(client, headers, case, "quote", scenario="inspection"))
    assert case["stage"] == "inspection"
    assert action(client, headers, case, "resubmit").status_code == 409
    case = upload(client, headers, case, "inspection_photo")
    case = ok(action(client, headers, case, "resubmit"))
    assert case["stage"] == "payment"
    case = ok(action(client, headers, case, "quote", scenario="rejected"))
    assert case["stage"] == "human" and case["handoff"]["status"] == "open"
    assert action(client, headers, case, "create_payment").status_code == 409


def test_stage_guards_and_documents(client):
    headers = login(client)
    case = new_case(client, headers)
    assert action(client, headers, case, "quote").status_code == 409
    assert action(client, headers, case, "confirm_info", reviewed=True).status_code == 409
    assert (
        client.put(
            f"/api/v1/cases/{case['id']}/vehicle",
            headers=headers,
            json=sample_vehicle(),
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/cases/{case['id']}/documents",
            headers=headers,
            data={"kind": "id_front"},
            files={"file": ("demo.png", image_bytes(), "image/png")},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/cases/{case['id']}/documents",
            headers=headers,
            data={"kind": "license_front"},
            files={"file": ("fake.png", b"not an image", "image/png")},
        ).status_code
        == 422
    )
    case = upload(client, headers, case, "license_front")
    assert "path" not in case["documents"]["license_front"]
    assert (
        client.get(
            f"/api/v1/cases/{case['id']}/documents/license_front", headers=headers
        ).status_code
        == 200
    )


def test_acl_salesperson_scope_and_batch_partial_failure(client):
    customer = login(client)
    sales = login(client, "salesperson")
    outsider = login(client, "salesperson", "S002")
    case = ready(client, customer)
    empty = new_case(client, customer, "粤B12345")
    path = f"/api/v1/cases/{case['id']}"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=sales).status_code == 200
    assert client.get(path, headers=outsider).status_code == 404
    assert client.get(path + "/documents/id_front", headers=outsider).status_code == 404
    payload = {
        "case_ids": [case["id"], empty["id"], case["id"]],
        "command": {"action": "quote"},
    }
    assert client.post("/api/v1/batch/actions", headers=customer, json=payload).status_code == 403
    results = ok(client.post("/api/v1/batch/actions", headers=sales, json=payload))["results"]
    assert len(results) == 2 and results[0]["ok"] and not results[1]["ok"]


def test_ocr_dispute_handoff_resume(client):
    customer, sales = login(client), login(client, "salesperson")
    case = vehicle_ready(client, customer)
    wrong = {**case["vehicle"], "owner_name": "李示例"}
    case = ok(client.put(f"/api/v1/cases/{case['id']}/vehicle", headers=customer, json=wrong))
    assert case["stage"] == "human"
    assert action(client, customer, case, "resume").status_code == 403
    assert action(client, sales, case, "resume").status_code == 409
    case = ok(
        client.post(
            f"/api/v1/cases/{case['id']}/handoff/resolve",
            headers=sales,
            json={"note": "已核对影像，允许提交修正字段"},
        )
    )
    case = ok(action(client, sales, case, "resume"))
    case = ok(client.put(f"/api/v1/cases/{case['id']}/vehicle", headers=customer, json=wrong))
    assert case["vehicle"]["owner_name"] == "李示例" and case["stage"] == "recommend"


def test_natural_language_and_two_plates(client):
    headers = login(client)
    case = vehicle_ready(client, headers)
    path = f"/api/v1/cases/{case['id']}/messages"
    full = ok(client.post(path, headers=headers, json={"message": "买全险"}))
    assert full["case"]["plan"] == {} and "需要明确" in full["reply"]
    draft = ok(client.post(path, headers=headers, json={"message": "平安交三"}))
    assert draft["case"]["plan"]["coverages"] == ["compulsory", "third_party"]
    assert "third_party_amount" not in draft["case"]["plan"]
    assert len(draft["case"]["pending_fields"]) <= 3
    done = ok(client.post(path, headers=headers, json={"message": "把三者改到200万，明天起保"}))
    assert done["case"]["plan"]["third_party_amount"] == 2000000
    assert not done["case"]["plan_confirmed"]
    second = ok(client.post(path, headers=headers, json={"message": "还有粤B12345和京A12345"}))
    assert second["case"]["title"] == "粤B12345"
    assert len(second["case_ids"]) == 3
    assert (
        ok(client.get(f"/api/v1/cases/{case['id']}", headers=headers))["vehicle"]["plate"]
        == "沪A12345"
    )


def test_plan_change_invalidates_confirmation(client):
    headers = login(client)
    case = ready(client, headers)
    case = ok(
        client.post(
            f"/api/v1/cases/{case['id']}/messages",
            headers=headers,
            json={"message": "三者改到300万"},
        )
    )["case"]
    assert (
        case["stage"] == "recommend" and not case["info_confirmed"] and not case["plan_confirmed"]
    )
    assert action(client, headers, case, "quote").status_code == 409


@pytest.mark.parametrize(
    "patch",
    [
        {"third_party_amount": None},
        {"start_date": (today() - timedelta(days=1)).isoformat()},
        {"start_date": (today() + timedelta(days=91)).isoformat()},
        {"coverages": ["medical"]},
        {"coverages": ["third_party"]},
        {"coverages": ["compulsory", "compulsory"]},
    ],
)
def test_invalid_plans_rejected(client, patch):
    headers = login(client)
    case = vehicle_ready(client, headers)
    response = client.put(
        f"/api/v1/cases/{case['id']}/plan", headers=headers, json={**plan(), **patch}
    )
    assert response.status_code == 422


def test_knowledge_citation_and_sse(client):
    headers = login(client)
    result = ok(client.get("/api/v1/knowledge", headers=headers, params={"q": "交三"}))
    assert result["total_entries"] == 12
    assert any(e["sheet"] == "motor_knowledge" for e in result["items"])
    case = new_case(client, headers)
    response = client.post(
        f"/api/v1/cases/{case['id']}/messages?stream=true",
        headers=headers,
        json={"message": "交三是什么意思"},
    )
    assert (
        "event: message" in response.text
        and "event: additional_info" in response.text
        and "event: done" in response.text
    )
    assert "motor_knowledge" in response.text


def test_persistence(client_factory):
    first = client_factory()
    headers = login(first)
    case = new_case(first, headers)
    second = client_factory()
    assert ok(second.get(f"/api/v1/cases/{case['id']}", headers=headers))["title"] == "沪A12345"


def test_payment_mismatch_never_issues(client_factory):
    class MismatchProvider(DemoProvider):
        def payment_status(self, case):
            return {
                "id": case["payment"]["id"],
                "status": "paid",
                "quote_id": case["quote"]["id"],
                "amount_cents": 1,
            }

    client = client_factory(MismatchProvider())
    headers = login(client)
    case = ready(client, headers)
    case = ok(action(client, headers, case, "quote"))
    case = ok(action(client, headers, case, "create_payment"))
    assert action(client, headers, case, "verify_payment").status_code == 502
    assert ok(client.get(f"/api/v1/cases/{case['id']}", headers=headers))["policy"] is None


def test_renewal_unknown_not_fabricated(client):
    headers = login(client)
    case = new_case(client, headers, "京A12345")
    assert (
        client.post(
            f"/api/v1/cases/{case['id']}/renewal",
            headers=headers,
            json={"identifier": "京A12345"},
        ).status_code
        == 404
    )
    assert ok(client.get(f"/api/v1/cases/{case['id']}", headers=headers))["renewal"] is None


def test_batch_entire_workflow(client):
    headers = login(client, "salesperson")
    created = ok(
        client.post(
            "/api/v1/batch/create",
            headers=headers,
            json={"identifiers": ["沪A12345", "粤B12345"]},
        )
    )["results"]
    cases = [r["case"] for r in created]
    ids = [c["id"] for c in cases]

    def prepare(operation, **extra):
        response = ok(
            client.post(
                "/api/v1/batch/prepare",
                headers=headers,
                json={
                    "case_ids": ids,
                    "operation": operation,
                    "reviewed": True,
                    **extra,
                },
            )
        )
        assert all(r["ok"] for r in response["results"]), response

    def batch_action(name):
        response = ok(
            client.post(
                "/api/v1/batch/actions",
                headers=headers,
                json={"case_ids": ids, "command": {"action": name, "reviewed": True}},
            )
        )
        assert all(r["ok"] for r in response["results"]), response
        return [r["case"] for r in response["results"]]

    prepare("lookup_renewal")
    prepare("confirm_vehicle")
    prepare("save_plan", plan=plan())
    cases = batch_action("confirm_plan")
    for case in cases:
        upload(client, headers, case, "id_front")
        upload(client, headers, case, "id_back")
    prepare("confirm_identity")
    batch_action("confirm_info")
    batch_action("quote")
    cases = batch_action("create_payment")
    for case in cases:
        ok(
            client.post(
                f"/api/v1/demo/cases/{case['id']}/pay",
                headers=headers,
                json={"token": case["payment"]["token"]},
            )
        )
    assert all(c["stage"] == "issued" for c in batch_action("verify_payment"))


def test_cancel_unpaid_and_requote(client):
    headers = login(client)
    case = ready(client, headers)
    case = ok(action(client, headers, case, "quote"))
    case = ok(action(client, headers, case, "create_payment"))
    old_id = case["payment"]["id"]
    case = ok(action(client, headers, case, "cancel_payment"))
    assert case["stage"] == "review" and case["payment"] is None
    case = ok(action(client, headers, case, "quote"))
    case = ok(action(client, headers, case, "create_payment"))
    assert case["payment"]["id"] != old_id
    ok(
        client.post(
            f"/api/v1/demo/cases/{case['id']}/pay",
            headers=headers,
            json={"token": case["payment"]["token"]},
        )
    )
    assert action(client, headers, case, "cancel_payment").status_code == 409


def test_gateway_failure_keeps_prior_state(client_factory):
    from app.core.exceptions import ApplicationError

    class FailingProvider(DemoProvider):
        def underwrite(self, case, scenario):
            raise ApplicationError("演示超时", 502)

    client = client_factory(FailingProvider())
    headers = login(client)
    case = ready(client, headers)
    assert action(client, headers, case, "quote").status_code == 502
    saved = ok(client.get(f"/api/v1/cases/{case['id']}", headers=headers))
    assert saved["stage"] == "review" and saved["quote"] is None and saved["info_confirmed"]


def test_recommendation_requires_explicit_acceptance(client):
    headers = login(client)
    case = vehicle_ready(client, headers)
    case = ok(action(client, headers, case, "recommend"))
    assert case["plan"] == {}
    assert case["recommendation"]["estimate"]["total_cents"] > 0
    assert action(client, headers, case, "confirm_plan", reviewed=True).status_code == 422
    case = ok(action(client, headers, case, "accept_recommendation"))
    assert case["plan"]["third_party_amount"] == 2000000 and case["plan"]["start_date"] is None
    assert not case["plan_confirmed"]
