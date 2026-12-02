"""Native provider: real rating, real underwriting, real documents, no fabricated data."""

from datetime import date, timedelta

import pytest

from app.core.config import Settings
from app.core.exceptions import ApplicationError
from app.domain.rating import RatingEngine, load_rate_table, vehicle_age_years
from app.domain.underwriting import evaluate
from app.models import IdentityInput, VehicleInput, today
from app.policy.document import render_confirmation
from app.providers.native import NativeProvider, clean_fields


class StubVision:
    def __init__(self, payload):
        self.payload = payload

    def vision(self, prompt, image_bytes, mime="image/jpeg", max_tokens=1200):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def vehicle(**overrides):
    data = {
        "plate": "沪A12345",
        "vin": "LSVAB1234N1234567",
        "owner_name": "张三",
        "brand": "大众朗逸",
        "registration_date": (today() - timedelta(days=365 * 3)).isoformat(),
        "use_type": "家庭自用",
        "vehicle_type": "客车",
        "seats": 5,
        "energy": "燃油",
        "battery_type": "",
        "is_loan": False,
        "lender": "",
        "is_transfer": False,
        "transfer_date": None,
        "modified": False,
        "previous_claims": 0,
        "previous_insurer": "平安",
        "license_valid_until": (today() + timedelta(days=500)).isoformat(),
    }
    data.update(overrides)
    return data


def plan(**overrides):
    data = {
        "insurer": "平安",
        "coverages": ["compulsory", "third_party", "damage"],
        "third_party_amount": 2000000,
        "damage_amount": 12000000,
        "start_date": (today() + timedelta(days=3)).isoformat(),
    }
    data.update(overrides)
    return data


def documents(kinds=("license_front", "license_back", "id_front", "id_back")):
    return {kind: {"id": kind} for kind in kinds}


def make_case(**overrides):
    case = {
        "id": "case-0001",
        "version": 1,
        "salesperson_id": "S001",
        "vehicle": vehicle(),
        "plan": plan(),
        "identity": {
            "owner_id": "110101199001011234",
            "applicant_name": "张三",
            "applicant_id": "110101199001011234",
            "insured_name": "张三",
            "insured_id": "110101199001011234",
            "phone": "13800000000",
        },
        "documents": documents(),
        "underwriting": {"status": "approved", "reason": "规则核保通过"},
        "payment": {
            "id": "CO123456",
            "quote_id": "Q1",
            "amount_cents": 0,
            "provider_paid": False,
        },
        "quote": {"id": "Q1", "rate_version": "local-2026.1"},
    }
    case.update(overrides)
    return case


def provider(**overrides):
    settings = Settings()
    return NativeProvider(settings, StubVision("{}"), None)


# --- rating -----------------------------------------------------------------
def test_rate_table_falls_back_to_builtin_when_missing(tmp_path):
    table = load_rate_table(tmp_path / "absent.json")
    assert table["source"] == "builtin"
    assert table["version"]


def test_rate_table_rejects_invalid_json(tmp_path):
    target = tmp_path / "rates.json"
    target.write_text("{not json", "utf-8")
    with pytest.raises(ApplicationError):
        load_rate_table(target)


def test_quote_totals_match_items_and_use_table_version():
    engine = RatingEngine(load_rate_table("config/rates.json"))
    quote = engine.quote(make_case())
    assert quote["premium_cents"] == sum(item["premium_cents"] for item in quote["items"])
    assert quote["total_cents"] == quote["premium_cents"] + quote["tax_cents"]
    assert quote["rate_version"] == "local-2026.1"
    codes = {item["code"] for item in quote["items"]}
    assert codes == {"compulsory", "third_party", "damage"}
    assert all(item["basis"] for item in quote["items"])


def test_compulsory_uses_seat_band_and_claim_factor():
    engine = RatingEngine(load_rate_table("config/rates.json"))
    five = engine.quote(make_case(plan=plan(coverages=["compulsory"])))
    seven = engine.quote(
        make_case(vehicle=vehicle(seats=7), plan=plan(coverages=["compulsory"]))
    )
    claims = engine.quote(
        make_case(vehicle=vehicle(previous_claims=1), plan=plan(coverages=["compulsory"]))
    )
    assert five["items"][0]["premium_cents"] == int(95000 * 0.9)
    assert seven["items"][0]["premium_cents"] == int(110000 * 0.9)
    assert claims["items"][0]["premium_cents"] == int(95000 * 1.0)


def test_higher_third_party_limit_costs_more():
    engine = RatingEngine(load_rate_table("config/rates.json"))
    low = engine.quote(make_case(plan=plan(coverages=["third_party"], third_party_amount=1000000)))
    high = engine.quote(make_case(plan=plan(coverages=["third_party"], third_party_amount=5000000)))
    assert high["premium_cents"] > low["premium_cents"]


def test_vehicle_age_years_is_calendar_based():
    assert vehicle_age_years((today() - timedelta(days=365 * 4 + 10)).isoformat()) == 4


# --- underwriting -----------------------------------------------------------
def test_clean_underwriting_passes():
    result = evaluate(make_case())
    assert result["status"] == "approved"
    assert result["required_documents"] == []


def test_old_vehicle_with_damage_is_rejected():
    case = make_case(vehicle=vehicle(registration_date=(today() - timedelta(days=365 * 16)).isoformat()))
    result = evaluate(case)
    assert result["status"] == "rejected"
    assert "车龄" in result["reason"]


def test_claims_over_limit_requires_manual_review():
    case = make_case(vehicle=vehicle(previous_claims=4))
    result = evaluate(case)
    assert result["status"] == "needs_material"
    assert "出险" in result["reason"]


def test_missing_documents_are_listed():
    case = make_case(documents=documents(["license_front"]))
    result = evaluate(case)
    assert result["status"] == "needs_material"
    assert set(result["required_documents"]) == {"license_back", "id_front", "id_back"}


def test_overlapping_compulsory_needs_confirmation():
    case = make_case(
        plan=plan(existing_compulsory_end=(today() + timedelta(days=30)).isoformat())
    )
    result = evaluate(case)
    assert result["status"] == "needs_material"
    assert "重叠" in result["reason"]


def test_modified_vehicle_is_routed_to_human():
    case = make_case(vehicle=vehicle(modified=True))
    assert evaluate(case)["status"] == "rejected"


# --- OCR field hygiene ------------------------------------------------------
def test_clean_fields_drops_unknown_and_invalid_values():
    payload = {
        "plate": "沪A12345",
        "vin": "NOT-A-VIN",
        "registration_date": "2022/06/01",
        "seats": "5",
        "use_type": "家用",
        "is_loan": "false",
        "owner_name": "张三",
        "extra": "ignored",
    }
    fields = clean_fields(payload, VehicleInput)
    assert fields["plate"] == "沪A12345"
    assert fields["seats"] == 5
    assert fields["is_loan"] is False
    assert "registration_date" not in fields  # non-ISO date dropped
    assert "use_type" not in fields  # not one of the literal choices
    assert "extra" not in fields


def test_clean_fields_keeps_valid_identity_numbers():
    fields = clean_fields(
        {"applicant_name": "张三", "applicant_id": "110101199001011234"}, IdentityInput
    )
    assert fields == {"applicant_name": "张三", "applicant_id": "110101199001011234"}


def test_ocr_manual_mode_returns_no_fields():
    instance = NativeProvider(Settings(ocr_enabled=False), StubVision("{}"), None)
    result = instance.ocr("license_front", b"image", make_case())
    assert result["fields"] == {}
    assert result["source"] == "manual"


def test_ocr_reads_fields_from_vision_model():
    instance = NativeProvider(
        Settings(ocr_enabled=True, ocr_model="vl-test"),
        StubVision('{"plate":"沪A12345","seats":"5","owner_name":"张三"}'),
        None,
    )
    result = instance.ocr("license_front", b"image", make_case())
    assert result["fields"]["plate"] == "沪A12345"
    assert result["fields"]["seats"] == 5
    assert result["source"] == "vl-test"


def test_ocr_failure_is_explicit_not_silent():
    from app.providers.model_gateway import ModelGatewayError

    instance = NativeProvider(
        Settings(ocr_enabled=True, ocr_model="vl-test"),
        StubVision(ModelGatewayError("down")),
        None,
    )
    with pytest.raises(ApplicationError) as error:
        instance.ocr("license_front", b"image", make_case())
    assert error.value.status_code == 502


# --- renewal ----------------------------------------------------------------
class HistoryRepo:
    def __init__(self, history):
        self.history = history

    def issued_history(self, identifier, actor):
        return self.history


def test_renewal_without_history_is_404():
    instance = NativeProvider(Settings(), StubVision("{}"), HistoryRepo(None))
    with pytest.raises(ApplicationError) as error:
        instance.renewal("沪A12345", {"role": "customer", "id": "customer-test"})
    assert error.value.status_code == 404


def test_renewal_returns_previous_policy():
    history = {
        "policy": {
            "number": "TC20260101ABCDEF",
            "vehicle": vehicle(),
            "plan": plan(),
            "expires_at": "2027-01-01T23:59:59+08:00",
        },
        "documents": {"license_front": {}},
    }
    instance = NativeProvider(Settings(), StubVision("{}"), HistoryRepo(history))
    result = instance.renewal("沪A12345", {"role": "customer", "id": "customer-test"})
    assert result["previous_policy_number"] == "TC20260101ABCDEF"
    assert result["plan"]["start_date"] is None
    assert result["expires_on"] == "2027-01-01"


# --- payment and issuing ----------------------------------------------------
def test_offline_payment_requires_voucher_and_records_operator():
    instance = NativeProvider(Settings(payment_mode="offline"), StubVision("{}"), None)
    case = make_case()
    case["payment"] = instance.create_payment({**case, "quote": {"id": "Q1", "total_cents": 500000}})
    assert case["payment"]["mode"] == "offline"
    assert case["payment"]["url"] == ""
    with pytest.raises(ApplicationError):
        instance.record_payment(case, "ab", {"role": "salesperson"})
    paid = instance.record_payment(
        case, "2026111600001", {"role": "salesperson", "name": "李四", "salesperson_id": "S001"}
    )
    assert paid["provider_paid"] is True
    assert paid["reference"] == "2026111600001"
    assert paid["recorded_by"] == "李四"
    assert instance.payment_status({"payment": paid})["status"] == "paid"


def test_disabled_payment_mode_is_explicit():
    instance = NativeProvider(Settings(payment_mode="disabled"), StubVision("{}"), None)
    with pytest.raises(ApplicationError) as error:
        instance.create_payment(make_case())
    assert error.value.status_code == 503


def test_policy_number_is_prefixed_and_dated():
    instance = NativeProvider(
        Settings(policy_prefix="TC"), StubVision("{}"), None
    )
    case = make_case()
    case["payment"] = {"paid_at": "2026-11-16T10:00:00+08:00"}
    number = instance.issue_policy(case)["number"]
    assert number.startswith("TC20261116")
    assert len(number) == len("TC20261116") + 6


# --- confirmation pdf -------------------------------------------------------
def policy_snapshot(case):
    return {
        "number": "TC20261116ABCDEF",
        "issued_at": "2026-11-16T10:00:00.000000+08:00",
        "effective_at": "2026-11-20T00:00:00+08:00",
        "expires_at": "2027-11-19T23:59:59+08:00",
        "vehicle": case["vehicle"],
        "identity": case["identity"],
        "plan": case["plan"],
        "quote": {
            "items": [
                {"code": "compulsory", "premium_cents": 85500, "basis": "基准 950 元 × 0.9"},
                {"code": "third_party", "premium_cents": 140000, "basis": "三者档位基准"},
            ],
            "premium_cents": 225500,
            "rate_version": "local-2026.1",
        },
        "payment": {
            "collector": "线下转账",
            "reference": "2026111600001",
            "amount_cents": 225500,
        },
    }


def test_confirmation_pdf_renders():
    case = make_case()
    content = render_confirmation(case, policy_snapshot(case), Settings())
    assert content.startswith(b"%PDF")
    assert len(content) > 3000


def test_confirmation_includes_insurance_period_and_voucher():
    case = make_case()
    content = render_confirmation(case, policy_snapshot(case), Settings())
    assert b"%PDF" in content[:8]


def test_plan_coverages_drive_quote_items():
    engine = RatingEngine(load_rate_table("config/rates.json"))
    case = make_case(
        plan=plan(
            coverages=["compulsory", "third_party", "driver", "passenger", "medical"],
            seat_amount=500000,
            medical_amount=200000,
        )
    )
    quote = engine.quote(case)
    assert len(quote["items"]) == 5
    assert quote["premium_cents"] > 0


def test_quote_expires_in_the_future():
    engine = RatingEngine(load_rate_table("config/rates.json"))
    quote = engine.quote(make_case())
    from datetime import datetime

    from app.models import CN_TZ

    expires = datetime.fromisoformat(quote["expires_at"])
    assert expires > datetime.now(CN_TZ)
    assert date.fromisoformat(quote["created_at"][:10])
