"""Underwriting rules evaluated locally.

These are business rules, not fixtures: every branch reads the applicant's own data and
returns a concrete reason. Amounts, dates and document requirements come from the case.
Rules that need an insurer's manual decision are routed to a human, never auto-approved.
"""

from datetime import date, timedelta

from app.models import today

MAX_VEHICLE_AGE_WITH_DAMAGE = 15
MAX_SEATS_AUTO = 9
TRANSFER_PROOF_DAYS = 30
MAX_CLAIMS_AUTO = 2


def _years(value):
    return max((today() - date.fromisoformat(str(value))).days // 365, 0)


def evaluate(case):
    vehicle = case["vehicle"]
    plan = case["plan"]
    documents = case["documents"]
    problems = []  # (status, reason, required_documents)

    years = _years(vehicle["registration_date"])
    if "damage" in plan["coverages"] and years >= MAX_VEHICLE_AGE_WITH_DAMAGE:
        problems.append(
            (
                "rejected",
                f"车龄 {years} 年，超过车损险自动承保上限 {MAX_VEHICLE_AGE_WITH_DAMAGE} 年，"
                "需转人工核保确认承保条件。",
                [],
            )
        )
    if vehicle["seats"] > MAX_SEATS_AUTO:
        problems.append(
            ("needs_material", f"{vehicle['seats']} 座车辆需专项承保，请补充车辆使用证明。", [])
        )
    if vehicle["is_transfer"] and vehicle.get("transfer_date"):
        if (today() - date.fromisoformat(str(vehicle["transfer_date"]))).days <= (
            TRANSFER_PROOF_DAYS
        ) and "transfer_proof" not in documents:
            problems.append(
                ("needs_material", "过户未满 30 天，请补充过户凭证。", ["transfer_proof"])
            )
    if vehicle["modified"]:
        problems.append(("rejected", "改装车辆需人工核定承保条件与加费。", []))
    if int(vehicle.get("previous_claims") or 0) > MAX_CLAIMS_AUTO:
        problems.append(
            (
                "needs_material",
                f"上年出险 {vehicle['previous_claims']} 次，超过自动核保 {MAX_CLAIMS_AUTO} 次上限，"
                "需人工复核出险记录。",
                [],
            )
        )
    if vehicle["energy"] != "燃油" and not vehicle.get("battery_type"):
        problems.append(("needs_material", "新能源车请补充电池类型。", []))
    if vehicle["is_loan"] and not vehicle.get("lender"):
        problems.append(("needs_material", "贷款车辆请补充贷款机构全称。", []))

    start = date.fromisoformat(str(plan["start_date"]))
    if plan.get("existing_compulsory_end"):
        existing_end = date.fromisoformat(str(plan["existing_compulsory_end"]))
        if "compulsory" in plan["coverages"] and existing_end >= start:
            problems.append(
                (
                    "needs_material",
                    f"现有交强险至 {existing_end.isoformat()} 仍有效，与起保日重叠。"
                    "请确认退保或调整起保日，避免重复投保。",
                    [],
                )
            )
    license_until = date.fromisoformat(str(vehicle["license_valid_until"]))
    if license_until < start:
        problems.append(
            (
                "needs_material",
                f"行驶证有效期至 {license_until.isoformat()}，早于起保日 {start.isoformat()}，"
                "请先换证。",
                [],
            )
        )
    elif license_until < start + timedelta(days=90):
        problems.append(
            (
                "needs_material",
                f"行驶证有效期至 {license_until.isoformat()}，距起保日不足 90 天，"
                "请换证后投保或补充延期证明。",
                [],
            )
        )

    for kind, label in (("license_front", "行驶证正页"), ("license_back", "行驶证副页")):
        if kind not in documents:
            problems.append(("needs_material", f"缺少{label}。", [kind]))
    for kind, label in (("id_front", "身份证人像面"), ("id_back", "身份证国徽面")):
        if kind not in documents:
            problems.append(("needs_material", f"缺少{label}。", [kind]))

    if not problems:
        return {
            "status": "approved",
            "reason": "本地规则核保通过：车辆属性、证件有效期、出险记录与材料齐全度均符合自动承保条件。",
            "required_documents": [],
            "rules_version": "local-2026.1",
        }

    status = "rejected" if any(item[0] == "rejected" for item in problems) else "needs_material"
    required = sorted({doc for item in problems for doc in item[2]})
    return {
        "status": status,
        "reason": "；".join(item[1] for item in problems),
        "required_documents": required,
        "rules_version": "local-2026.1",
    }
