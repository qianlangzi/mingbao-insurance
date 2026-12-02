from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import DBAPIError

from app.infra.tables import audit_events
from app.models import today
from app.rag.ingestion import IngestionService, digest

PATH = "/api/v1/advisor/consultations"


def login(client, salesperson_id):
    session = client.post(
        "/api/v1/auth/demo",
        json={"role": "customer", "salesperson_id": salesperson_id},
    ).json()
    return {"Authorization": f"Bearer {session['token']}"}


def test_adopted_plan_is_idempotent_persisted_and_auditable(client):
    customer = login(client, "S001")
    other = login(client, "S002")
    client.app.state.container.auth.tokens = {
        "audit-test": {"role": "auditor", "salesperson_id": "AUDIT", "id": "verifier"}
    }
    auditor_session = client.post("/api/v1/auth/token", json={"token": "audit-test"}).json()
    auditor = {"Authorization": f"Bearer {auditor_session['token']}"}

    streamed = client.post(
        f"{PATH}?stream=true", headers=customer, json={"intent": "compare"}
    )
    assert streamed.status_code == 200
    assert streamed.headers["content-type"].startswith("text/event-stream")
    assert "event: additional_info" in streamed.text
    assert 'event: done\ndata: "END"' in streamed.text
    turn = client.get(PATH, headers=customer).json()[0]
    assert len(turn["options"]) == 2
    assert not client.get(PATH, headers=other).json()

    application_url = f"{PATH}/{turn['id']}/application"
    selection = {
        "option_id": turn["options"][1]["id"],
        "insurer": "人保",
        "start_date": today().isoformat(),
    }
    assert client.post(application_url, headers=other, json=selection).status_code == 404
    assert client.post(application_url, headers=customer, json=selection | {
        "option_id": "invented",
    }).status_code == 422

    ready = Barrier(2)

    def adopt():
        ready.wait(timeout=5)
        return client.post(application_url, headers=customer, json=selection)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(adopt) for _ in range(2)]
        results = [operation.result(timeout=15) for operation in pending]

    assert [reply.status_code for reply in results] == [200, 200]
    case = results[0].json()
    assert case == results[1].json()
    assert case["consultation"]["consultation_id"] == turn["id"]
    assert case["plan"]["third_party_amount"] == 3_000_000
    assert case["plan"]["start_date"] == selection["start_date"]
    assert case["plan_confirmed"] is False
    assert len(client.get("/api/v1/cases", headers=customer).json()) == 1
    assert client.get(PATH, headers=customer).json()[0]["case_id"] == case["id"]
    assert client.post(application_url, headers=customer, json=selection | {
        "insurer": "平安",
    }).status_code == 409

    case_url = f"/api/v1/cases/{case['id']}"
    timeline = f"/api/v1/audit/cases/{case['id']}/events"
    assert client.get(case_url, headers=auditor).status_code == 403
    assert client.get(timeline, headers=customer).status_code == 403
    attempt = client.post(f"{case_url}/actions", headers=customer, json={"action": "quote"})
    assert attempt.status_code == 409
    events = client.get(timeline, headers=auditor).json()["items"]
    assert [event["action"] for event in events] == ["advisor_plan_adopted", "quote"]
    assert events[1]["request_id"] == attempt.headers["x-request-id"]
    assert events[1]["outcome"] != "ok"
    assert "attachment" in client.get(
        f"{timeline}?export=true", headers=auditor
    ).headers["content-disposition"]
    trail = client.get(timeline, headers=auditor).json()["items"]
    assert [event["action"] for event in trail[-2:]] == ["audit_read", "audit_exported"]

    with pytest.raises(DBAPIError, match="append-only"):
        with client.app.state.container.db.engine.begin() as connection:
            connection.execute(delete(audit_events).where(audit_events.c.case_id == case["id"]))


def test_citations_can_recover_reviewed_text_and_only_the_owner_can_attach_it(client, tmp_path):
    services = client.app.state.container
    services.advisor.allow_unreviewed = False
    customer = login(client, "S001")
    other = login(client, "S002")
    excerpt = "测试条款专用编号：苹果演示条款，约定资料只用于验证原文引用。"
    source = tmp_path / "synthetic-advisor.md"
    source.write_text(f"# 苹果演示条款\n{excerpt}\n", encoding="utf-8")
    question = {"intent": "clause", "question": "苹果演示条款"}
    ingester = IngestionService(
        services.knowledge_repository, services.vectors, services.embedding, services.objects
    )
    ingester.ingest(source)
    refusal = client.post(PATH, headers=customer, json=question).json()
    assert refusal["answer_mode"] == "abstained"
    approved = ingester.ingest(
        source, approval={"reviewer": "test-reviewer", "checksum": digest(source.read_bytes())}
    )
    response = client.post(PATH, headers=customer, json=question)
    assert response.status_code == 200
    turn = response.json()
    citation = turn["sources"][0]
    assert citation["revision_id"] == approved["revision_id"]
    citation_url = f"{PATH}/{turn['id']}/sources/{citation['chunk_id']}"
    assert client.get(citation_url, headers=other).status_code == 404
    assert client.get(citation_url, headers=customer).json()["text"] == excerpt

    comparison = client.post(PATH, headers=customer, json={"intent": "compare"}).json()
    case = client.post(
        f"{PATH}/{comparison['id']}/application",
        headers=customer,
        json={
            "option_id": comparison["options"][0]["id"],
            "insurer": "人保",
            "start_date": today().isoformat(),
            "evidence_id": turn["id"],
        },
    ).json()
    assert case["consultation"]["sources"] == [citation]
