"""End-to-end check of the native provider: OCR -> quote -> underwrite -> payment -> issue.

Runs without PostgreSQL, MinIO, Milvus or cloud credentials. OCR is served by an
OpenAI-compatible endpoint you point at with --base-url (defaults to the local mock).
The output PDF is written to output/ for inspection.

    python -m scripts.verify_native_flow --base-url http://127.0.0.1:11436/v1
"""

import argparse
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from PIL import Image

from app.core.config import Settings
from app.domain.rating import load_rate_table
from app.policy.document import render_confirmation
from app.providers.model_gateway import ModelGateway
from app.providers.native import NativeProvider

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "output"


def license_image():
    buffer = io.BytesIO()
    Image.new("RGB", (640, 400), (245, 245, 245)).save(buffer, "JPEG")
    return buffer.getvalue()


def build_case(fields):
    vehicle = {
        "plate": fields.get("plate") or "沪A12345",
        "vin": fields.get("vin") or "LSVAB1234N1234567",
        "owner_name": fields.get("owner_name") or "张示例",
        "brand": fields.get("brand") or "大众朗逸",
        "registration_date": fields.get("registration_date") or "2022-06-01",
        "use_type": fields.get("use_type") or "家庭自用",
        "vehicle_type": fields.get("vehicle_type") or "客车",
        "seats": int(fields.get("seats") or 5),
        "energy": fields.get("energy") or "燃油",
        "battery_type": "",
        "is_loan": False,
        "lender": "",
        "is_transfer": False,
        "transfer_date": None,
        "modified": False,
        "previous_claims": 0,
        "previous_insurer": "平安",
        "license_valid_until": fields.get("license_valid_until")
        or (date.today() + timedelta(days=400)).isoformat(),
    }
    return {
        "id": "verify-0001",
        "version": 1,
        "salesperson_id": "S001",
        "vehicle": vehicle,
        "plan": {
            "insurer": "平安",
            "coverages": ["compulsory", "third_party", "damage"],
            "third_party_amount": 2000000,
            "damage_amount": 12000000,
            "start_date": (date.today() + timedelta(days=3)).isoformat(),
        },
        "identity": {
            "owner_id": "110101199001011234",
            "applicant_name": "张示例",
            "applicant_id": "110101199001011234",
            "insured_name": "张示例",
            "insured_id": "110101199001011234",
            "phone": "13800000000",
        },
        "documents": {
            kind: {"id": kind}
            for kind in ("license_front", "license_back", "id_front", "id_back")
        },
        "payment": None,
        "quote": None,
        "policy": None,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:11436/v1")
    parser.add_argument("--key", default="mock")
    parser.add_argument("--model", default="mock-chat")
    parser.add_argument("--vision-model", default="mock-vision")
    args = parser.parse_args()

    settings = Settings(
        provider_mode="native",
        demo_allowed=False,
        llm_url=args.base_url,
        llm_key=args.key,
        llm_model=args.model,
        ocr_enabled=True,
        ocr_model=args.vision_model,
        payment_mode="offline",
    )
    gateway = ModelGateway(settings)
    provider = NativeProvider(settings, gateway, None)
    steps = []
    try:
        ocr = provider.ocr("license_front", license_image(), {"vehicle": {}})
        fields = ocr["fields"]
        if not fields:
            raise SystemExit("OCR returned no fields; check the vision endpoint")
        steps.append(("OCR", f"source={ocr['source']} fields={len(fields)}"))

        case = build_case(fields)
        quote = provider.quote(case)
        if quote["premium_cents"] != sum(item["premium_cents"] for item in quote["items"]):
            raise SystemExit("quote totals do not add up")
        steps.append(
            (
                "报价",
                f"{quote['id']} 合计 {quote['total_cents'] / 100:.2f} 元 "
                f"费率版本 {quote['rate_version']}",
            )
        )

        case["quote"] = quote
        underwriting = provider.underwrite(case, "normal")
        if underwriting["status"] != "approved":
            raise SystemExit(f"核保未通过：{underwriting['reason']}")
        case["underwriting"] = underwriting
        steps.append(("核保", underwriting["reason"]))
        case["stage"] = "payment"

        payment = provider.create_payment(case)
        case["payment"] = payment
        steps.append(("收款单", f"{payment['id']} 模式 {payment['mode']}"))

        paid = provider.record_payment(
            case, "VERIFY-20261116-0001", {"role": "salesperson", "name": "验证业务员"}
        )
        case["payment"] = paid
        status = provider.payment_status(case)
        if status["status"] != "paid":
            raise SystemExit("payment status did not become paid")
        steps.append(("线下收款", f"凭证 {paid['reference']} 登记人 {paid['recorded_by']}"))

        issued = provider.issue_policy(case)
        case["policy"] = {
            **issued,
            "identity": case["identity"],
            "vehicle": case["vehicle"],
            "plan": case["plan"],
            "quote": quote,
            "payment": {
                "collector": paid["collector"],
                "reference": paid["reference"],
                "amount_cents": paid["amount_cents"],
            },
            "effective_at": case["plan"]["start_date"] + "T00:00:00+08:00",
            "expires_at": (date.today() + timedelta(days=368)).isoformat()
            + "T23:59:59+08:00",
            "maintenance": [],
        }
        steps.append(("出单", issued["number"]))

        pdf = render_confirmation(case, case["policy"], settings)
        OUTPUT.mkdir(exist_ok=True)
        target = OUTPUT / "native-flow-confirmation.pdf"
        target.write_bytes(pdf)
        steps.append(("确认书", f"{target} ({len(pdf)} bytes)"))
    finally:
        gateway.close()

    table = load_rate_table(settings.rate_table)
    print(json.dumps({"steps": steps, "rate_source": table.get("source")}, ensure_ascii=False, indent=2))
    print("NATIVE_FLOW_OK")


if __name__ == "__main__":
    sys.exit(main())
