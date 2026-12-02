"""外部能力适配层。演示返回值明确携带 demo 标记。"""

import hashlib
import secrets
from datetime import datetime, timedelta

from app.core.exceptions import ApplicationError
from app.models import CN_TZ, COVERAGES, now, today

DEMO_VIN = "LSVAB1234N1234567"
DEMO_ID = "110101199001011234"


def sample_vehicle(plate="沪A12345", vin=DEMO_VIN):
    return {
        "plate": plate,
        "vin": vin,
        "owner_name": "张示例",
        "brand": "大众朗逸 1.5L（演示车型）",
        "registration_date": "2022-06-01",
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
        "license_valid_until": (today() + timedelta(days=365)).isoformat(),
    }


def sample_identity():
    return {
        "owner_id": DEMO_ID,
        "applicant_name": "张示例",
        "applicant_id": DEMO_ID,
        "insured_name": "张示例",
        "insured_id": DEMO_ID,
        "phone": "13800000000",
        "relation": "本人",
        "insured_relation": "本人",
    }


class DemoProvider:
    mode = "demo"
    demo_plates = ["沪A12345", "粤B12345"]

    def ocr(self, kind, content, case):
        fields = {}
        if kind == "license_front":
            plate = case["vehicle"].get("plate", "沪A12345")
            sample_vin = (
                DEMO_VIN
                if plate == "沪A12345"
                else "LSVAB"
                + str(int(hashlib.sha256(plate.encode()).hexdigest()[:12], 16)).zfill(15)[:12]
            )
            fields = sample_vehicle(plate, case["vehicle"].get("vin", sample_vin))
        elif kind == "id_front":
            fields = sample_identity()
        return {"fields": fields, "demo": True, "needs_review": True}

    def renewal(self, identifier, actor):
        fixtures = {"沪A12345": DEMO_VIN, "粤B12345": "LSVAB1234N1234568"}
        for plate, vin in fixtures.items():
            if identifier in (plate, vin):
                return {
                    "vehicle": sample_vehicle(plate, vin),
                    "plan": {
                        "insurer": "平安",
                        "coverages": ["compulsory", "third_party", "damage"],
                        "third_party_amount": 2000000,
                        "damage_amount": 120000,
                        "seat_amount": None,
                        "medical_amount": None,
                        "start_date": None,
                    },
                    "previous_policy_number": "DEMO-LAST-" + plate,
                    "expires_on": (today() + timedelta(days=20)).isoformat(),
                    "ncd": "演示记录，真实系数由保司返回",
                    "documents_verified": True,
                    "demo": True,
                }
        raise ApplicationError(
            "未查询到上年记录。演示车牌：沪A12345、粤B12345；新客户请上传行驶证。", 404
        )

    def quote(self, case):
        plan = case["plan"]
        factors = {"平安": 100, "人保": 98, "太平洋": 96}
        seats = case["vehicle"].get("seats", 5)
        amounts = {
            "compulsory": 95000,
            "third_party": (plan.get("third_party_amount") or 0) // 25,
            "damage": (plan.get("damage_amount") or 0) * 2,
            "driver": (plan.get("seat_amount") or 0) // 20,
            "passenger": (plan.get("seat_amount") or 0) * max(seats - 1, 0) // 30,
            "medical": (plan.get("medical_amount") or 0) // 10,
        }
        items = [
            {
                "code": code,
                "name": COVERAGES[code],
                "premium_cents": amounts[code] * factors[plan["insurer"]] // 100,
            }
            for code in plan["coverages"]
        ]
        ref = hashlib.sha256((case["id"] + str(case["version"])).encode()).hexdigest()[:14]
        return {
            "id": "DEMO-Q-" + ref,
            "items": items,
            "premium_cents": sum(item["premium_cents"] for item in items),
            "tax_cents": 0,
            "total_cents": sum(item["premium_cents"] for item in items),
            "expires_at": (datetime.now(CN_TZ) + timedelta(minutes=30)).isoformat(),
            "created_at": now(),
            "demo": True,
            "note": "测试算法金额；车船税演示为0元。真实保费和税额由保司接口返回。",
        }

    def underwrite(self, case, scenario):
        if scenario == "rejected":
            return {
                "status": "rejected",
                "reason": "演示拒保：需要人工核实承保条件",
                "required_documents": [],
                "demo": True,
            }
        if scenario == "inspection" and not any(
            kind in case["documents"] for kind in ("inspection_photo", "inspection_video")
        ):
            return {
                "status": "needs_material",
                "reason": "请补充检车照片或验车视频后重新提交",
                "required_documents": ["inspection_photo", "inspection_video"],
                "demo": True,
            }
        return {
            "status": "approved",
            "reason": "演示核保通过",
            "required_documents": [],
            "demo": True,
        }

    def create_payment(self, case):
        order_id = "DEMO-P-" + secrets.token_hex(8)
        return {
            "id": order_id,
            "case_id": case["id"],
            "quote_id": case["quote"]["id"],
            "amount_cents": case["quote"]["total_cents"],
            "status": "pending",
            "token": secrets.token_urlsafe(32),
            "provider_paid": False,
            "url": f"/?checkout={case['id']}",
            "demo": True,
        }

    def payment_status(self, case):
        payment = case["payment"]
        return {
            "id": payment["id"],
            "quote_id": payment["quote_id"],
            "status": "paid" if payment["provider_paid"] else "pending",
            "amount_cents": payment["amount_cents"],
            "demo": True,
        }

    def cancel_payment(self, case):
        return {
            "id": case["payment"]["id"],
            "status": "paid" if case["payment"]["provider_paid"] else "cancelled",
        }

    def issue_policy(self, case):
        return {
            "number": "DEMO-AUTO-" + case["id"][:8].upper(),
            "issued_at": now(),
            "demo": True,
        }

    def handoff(self, case, reason):
        return {
            "id": "DEMO-H-" + secrets.token_hex(6),
            "status": "open",
            "reason": reason,
            "created_at": now(),
            "demo": True,
        }
