"""Deterministic premium calculation.

Every number here comes from a rate table file, never from a hardcoded fixture.
The table is versioned so a quote can always be traced back to the rates that made it.
Replace `config/rates.json` with the filed rate table before quoting real business.
"""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from app.core.exceptions import ApplicationError
from app.models import CN_TZ, COVERAGES, now, today

DEFAULT_TABLE = {
    "version": "builtin-2026.1",
    "currency_unit": "cent",
    "compulsory": {"lt_6_seats": 95000, "ge_6_seats": 110000},
    "compulsory_ncd": {"0": 0.90, "1": 1.00, "2": 1.10},
    "third_party_tiers": [
        {"amount": 1000000, "premium": 110000},
        {"amount": 2000000, "premium": 140000},
        {"amount": 3000000, "premium": 170000},
        {"amount": 5000000, "premium": 220000},
        {"amount": 10000000, "premium": 360000},
    ],
    "damage_rate": 0.0125,
    "driver_rate": 0.0018,
    "passenger_rate": 0.0015,
    "medical_rate": 0.0009,
    "vehicle_age_factor": [
        {"max_years": 1, "factor": 1.08},
        {"max_years": 3, "factor": 1.00},
        {"max_years": 6, "factor": 1.05},
        {"max_years": 10, "factor": 1.15},
        {"max_years": 15, "factor": 1.30},
        {"max_years": 99, "factor": 1.60},
    ],
    "energy_factor": {"燃油": 1.00, "混动": 0.98, "纯电": 0.96},
    "insurer_factor": {"平安": 1.00, "人保": 0.99, "太平洋": 0.97},
    "channel_factor": 1.00,
    "tax_note": "车船税按排量由税务机关核定，本系统未采集排量，暂不计入在线报价。",
}


def load_rate_table(path):
    """Load an external rate table; fall back to the built-in baseline."""
    target = Path(path)
    if not target.exists():
        table = json.loads(json.dumps(DEFAULT_TABLE))
        table["source"] = "builtin"
        return table
    try:
        table = json.loads(target.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApplicationError(f"费率表无法读取：{target}", 500) from exc
    if not isinstance(table, dict) or not table.get("version"):
        raise ApplicationError("费率表缺少 version 字段", 500)
    table.setdefault("source", str(target))
    return table


def vehicle_age_years(registration_date):
    registered = datetime.fromisoformat(str(registration_date)).date()
    return max((today() - registered).days // 365, 0)


def _age_factor(table, years):
    for band in table["vehicle_age_factor"]:
        if years <= band["max_years"]:
            return band["factor"]
    return table["vehicle_age_factor"][-1]["factor"]


def _third_party_premium(table, amount):
    tiers = sorted(table["third_party_tiers"], key=lambda item: item["amount"])
    for tier in tiers:
        if amount <= tier["amount"]:
            return tier["premium"], tier["amount"]
    # Above the highest filed tier: extend at the marginal rate of the last tier.
    top = tiers[-1]
    extra = amount / top["amount"]
    return int(round(top["premium"] * extra)), amount


def _yuan(value):
    return f"{value / 100:.2f}"


class RatingEngine:
    def __init__(self, table):
        self.table = table

    @property
    def version(self):
        return f"{self.table['version']}"

    def _compulsory(self, case, claims):
        base = self.table["compulsory"]
        factor = self.table["compulsory_ncd"].get(str(min(claims, 2)), 1.10)
        premium = base["lt_6_seats"] if case["vehicle"]["seats"] < 6 else base["ge_6_seats"]
        return int(round(premium * factor)), f"基准 {_yuan(premium)} 元 × 浮动系数 {factor}"

    def quote(self, case):
        vehicle, plan = case["vehicle"], case["plan"]
        insurer = plan["insurer"]
        claims = int(vehicle.get("previous_claims") or 0)
        years = vehicle_age_years(vehicle["registration_date"])
        age_factor = _age_factor(self.table, years)
        energy_factor = self.table["energy_factor"].get(vehicle.get("energy", "燃油"), 1.0)
        insurer_factor = self.table["insurer_factor"].get(insurer, 1.0)
        channel = self.table.get("channel_factor", 1.0)
        commercial_factor = age_factor * energy_factor * insurer_factor * channel
        items = []
        for code in plan["coverages"]:
            if code == "compulsory":
                premium, basis = self._compulsory(case, claims)
            elif code == "third_party":
                amount = plan.get("third_party_amount") or 0
                base, filed = _third_party_premium(self.table, amount)
                premium = int(round(base * commercial_factor))
                basis = (
                    f"三者保额 {amount / 10000:.0f} 万元，档位基准 {_yuan(base)} 元，"
                    f"车龄系数 {age_factor}、能源系数 {energy_factor}、保司系数 {insurer_factor}"
                )
                if filed != amount:
                    basis += "（超出费率表最高档，按边际费率外推）"
            elif code == "damage":
                amount = plan.get("damage_amount") or 0
                premium = int(round(amount * self.table["damage_rate"] * commercial_factor))
                basis = (
                    f"车损保额 {_yuan(amount)} 元 × 基准费率 {self.table['damage_rate']:.4f} "
                    f"× 综合系数 {commercial_factor:.4f}"
                )
            elif code == "driver":
                amount = plan.get("seat_amount") or 0
                premium = int(round(amount * self.table["driver_rate"] * commercial_factor))
                basis = f"司机座位保额 {_yuan(amount)} 元 × 费率 {self.table['driver_rate']}"
            elif code == "passenger":
                amount = plan.get("seat_amount") or 0
                seats = max(int(vehicle.get("seats", 5)) - 1, 0)
                premium = int(
                    round(amount * seats * self.table["passenger_rate"] * commercial_factor)
                )
                basis = f"乘客 {seats} 座 × 保额 {_yuan(amount)} 元 × 费率 {self.table['passenger_rate']}"
            elif code == "medical":
                amount = plan.get("medical_amount") or 0
                premium = int(round(amount * self.table["medical_rate"] * commercial_factor))
                basis = f"医保外保额 {_yuan(amount)} 元 × 费率 {self.table['medical_rate']}"
            else:  # pragma: no cover - coverage codes are validated upstream
                raise ApplicationError(f"未知险种 {code}", 422)
            items.append(
                {
                    "code": code,
                    "name": COVERAGES[code],
                    "premium_cents": max(premium, 0),
                    "basis": basis,
                }
            )
        premium_cents = sum(item["premium_cents"] for item in items)
        if premium_cents <= 0:
            raise ApplicationError("费率表计算出的保费为 0，请检查保额与费率配置", 500)
        digest = hashlib.sha256(
            (case["id"] + str(case["version"]) + self.version).encode()
        ).hexdigest()[:12]
        return {
            "id": f"Q{digest.upper()}",
            "items": items,
            "premium_cents": premium_cents,
            "tax_cents": 0,
            "total_cents": premium_cents,
            "expires_at": (datetime.now(CN_TZ) + timedelta(minutes=30)).isoformat(),
            "created_at": now(),
            "rate_version": self.version,
            "rate_source": self.table.get("source", "builtin"),
            "insurer": insurer,
            "note": self.table.get("tax_note", ""),
        }
