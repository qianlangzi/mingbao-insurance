from dataclasses import replace

from fastapi.testclient import TestClient
from test_native_provider import vehicle
from test_workflow import action, ok, plan, upload

from app.main import create_app
from app.providers import sample_identity


def access(client, token):
    response = ok(client.post("/api/v1/auth/token", json={"token": token}))
    return {"Authorization": f"Bearer {response['token']}"}


def test_native_application_through_confirmation_and_audit(settings, embedding, models):
    accounts = (
        '{"native-customer":{"id":"native-customer","role":"customer","salesperson_id":"S001"},'
        '"native-staff":{"id":"native-staff","role":"salesperson","salesperson_id":"S001"},'
        '"native-auditor":{"id":"native-auditor","role":"auditor","salesperson_id":"AUDIT"}}'
    )
    native = replace(
        settings,
        provider_mode="native",
        demo_allowed=False,
        ocr_enabled=False,
        payment_mode="offline",
        auth_tokens=accounts,
    )
    with TestClient(create_app(native, embedding=embedding, models=models)) as client:
        customer = access(client, "native-customer")
        staff = access(client, "native-staff")
        auditor = access(client, "native-auditor")
        assert client.post("/api/v1/auth/demo", json={}).status_code == 404

        advisor = "/api/v1/advisor/consultations"
        comparison = ok(client.post(advisor, headers=customer, json={"intent": "compare"}))
        selection = {
            "option_id": comparison["options"][0]["id"],
            "insurer": "平安",
            "start_date": plan()["start_date"],
        }
        case = ok(
            client.post(
                f"{advisor}/{comparison['id']}/application", headers=customer, json=selection
            )
        )
        base = f"/api/v1/cases/{case['id']}"
        for kind in ("license_front", "license_back"):
            case = upload(client, customer, case, kind)
            assert case["documents"][kind]["ocr"]["source"] == "manual"
        identity = sample_identity()
        vehicle_info = vehicle(owner_name=identity["applicant_name"])
        case = ok(client.put(f"{base}/vehicle", headers=customer, json=vehicle_info))
        case = ok(action(client, customer, case, "confirm_plan", reviewed=True))
        for kind in ("id_front", "id_back"):
            case = upload(client, customer, case, kind)
        case = ok(client.put(f"{base}/identity", headers=customer, json=identity))
        case = ok(action(client, customer, case, "confirm_info", reviewed=True))
        case = ok(action(client, customer, case, "quote"))
        assert case["quote"]["rate_version"]
        assert case["underwriting"]["status"] == "approved"

        case = ok(action(client, customer, case, "create_payment"))
        assert case["payment"]["mode"] == "offline"
        assert action(client, customer, case, "verify_payment").status_code == 409
        voucher = {"reference": "TEST-NO-FUNDS-E2E"}
        assert (
            client.post(f"{base}/payment/offline", headers=customer, json=voucher).status_code
            == 403
        )
        case = ok(client.post(f"{base}/payment/offline", headers=staff, json=voucher))
        assert case["payment"]["reference"] == voucher["reference"]
        issued = ok(action(client, customer, case, "verify_payment"))
        repeated = ok(action(client, customer, case, "verify_payment"))
        assert issued["policy"] == repeated["policy"]
        pdf = client.get(f"{base}/policy.pdf", headers=customer)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

        trail = f"/api/v1/audit/cases/{case['id']}/events"
        assert client.get(trail, headers=customer).status_code == 403
        events = ok(client.get(trail, headers=auditor))["items"]
        assert {"advisor_plan_adopted", "quote", "offline_payment_recorded", "verify_payment"} <= {
            event["action"] for event in events
        }
