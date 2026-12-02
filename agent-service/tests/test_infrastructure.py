from concurrent.futures import ThreadPoolExecutor
from threading import Event

from sqlalchemy import select
from test_workflow import action, image_bytes, login, new_case, ok, ready, upload

from app.infra.tables import cases as case_table
from app.infra.tables import documents, messages
from app.providers import DemoProvider


def test_relational_storage_and_private_object_download(client):
    headers = login(client)
    case = upload(client, headers, new_case(client, headers), "license_front")
    services = client.app.state.container
    with services.db.engine.connect() as connection:
        row = (
            connection.execute(select(case_table).where(case_table.c.id == case["id"]))
            .mappings()
            .one()
        )
        assert "messages" not in row["workflow"] and "documents" not in row["workflow"]
        assert connection.execute(
            select(messages.c.id).where(messages.c.case_id == case["id"])
        ).first()
        doc = (
            connection.execute(select(documents).where(documents.c.case_id == case["id"]))
            .mappings()
            .one()
        )
    assert "path" not in case["documents"]["license_front"]
    assert "object_key" not in case["documents"]["license_front"]
    assert services.objects.read(doc["object_key"]) == image_bytes()
    response = client.get(f"/api/v1/cases/{case['id']}/documents/license_front", headers=headers)
    assert response.content == image_bytes()
    assert client.get(f"/api/v1/cases/{case['id']}/documents/license_front").status_code == 401


def test_external_request_holds_no_db_connection_or_global_write_lock(client_factory):
    entered, release = Event(), Event()

    class WaitingProvider(DemoProvider):
        def underwrite(self, case, scenario):
            entered.set()
            assert release.wait(timeout=15)
            return super().underwrite(case, scenario)

    client = client_factory(WaitingProvider())
    headers = login(client)
    case = ready(client, headers)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(action, client, headers, case, "quote")
        try:
            assert entered.wait(timeout=5)
            assert client.app.state.container.db.engine.pool.checkedout() == 0
            conflict = action(client, headers, case, "quote")
            assert conflict.status_code == 409
            assert conflict.json()["code"] == "OPERATION_IN_PROGRESS"
            assert new_case(client, headers, "粤B12345")["stage"] == "collect"
        finally:
            release.set()
        assert ok(future.result(timeout=5))["stage"] == "payment"


def test_readiness_reports_dependency_outage(client, monkeypatch):
    services = client.app.state.container
    assert client.get("/health").json()["dependencies"] == {
        "postgres": "ok",
        "minio": "ok",
        "milvus": "ok",
    }

    def fail():
        raise ConnectionError("not reachable")

    monkeypatch.setattr(services.vectors, "count", fail)
    assert client.get("/health/ready").status_code == 503
    assert client.get("/health/live").status_code == 200


def test_model_outage_does_not_fail_readiness(client, monkeypatch):
    services = client.app.state.container
    monkeypatch.setattr(services.settings, "rag_generation", "llm")
    monkeypatch.setattr(services.generator, "check", lambda: False)
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["model_services"] == {"llm": "unavailable"}


def test_optimistic_version_rejects_stale_snapshot(client):
    import pytest
    from sqlalchemy import update

    from app.core.exceptions import ApplicationError

    headers = login(client)
    case = new_case(client, headers)
    services = client.app.state.container
    actor = services.auth.actor(headers["Authorization"][7:])
    with pytest.raises(ApplicationError, match="资料已更新"):
        with services.cases.edit(case["id"], actor) as draft:
            draft["title"] = "stale"
            with services.db.engine.begin() as connection:
                connection.execute(
                    update(case_table)
                    .where(case_table.c.id == case["id"])
                    .values(version=case["version"] + 1)
                )
    assert services.cases.get(case["id"], actor)["title"] != "stale"
