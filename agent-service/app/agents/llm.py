import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.models import Coverage
from app.providers.model_gateway import (
    ModelGateway,
    ModelGatewayError,
    extract_json_object,
)


class PlanPatch(BaseModel):
    insurer: Literal["平安", "人保", "太平洋"] | None = None
    coverages: list[Coverage] | None = Field(default=None, max_length=6)
    third_party_amount: StrictInt | None = None
    damage_amount: StrictInt | None = None
    seat_amount: StrictInt | None = None
    medical_amount: StrictInt | None = None
    start_date: date | None = None
    existing_compulsory_end: date | None = None


class Interpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["plan", "knowledge", "clarify"]
    patch: PlanPatch = Field(default_factory=PlanPatch)
    reply: str = Field(default="", max_length=600)


def interpret(settings, message, plan, gateway=None):
    """可选模型只提取提案；确认、核保与付款仍由服务端状态机执行。"""
    if not (settings.llm_url and settings.llm_model):
        return None
    owns = gateway is None
    gateway = gateway or ModelGateway(settings)
    system = """你是车险信息提取助手。返回 JSON {intent, patch, reply}。
intent 只能为 plan/knowledge/clarify。用户要求修改方案才用 plan。
patch 只包含用户明确表达的 insurer(平安/人保/太平洋)、coverages(compulsory/third_party/damage/driver/passenger/medical)、third_party_amount、damage_amount、seat_amount、medical_amount(元)、start_date(YYYY-MM-DD)、existing_compulsory_end。
不补全缺失项，不推断默认保额或日期；全险含义不明确时追问；不输出价格和承保结论；不得确认方案、调用支付或出单。"""
    try:
        messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": json.dumps(
                    {"message": message, "current_plan": plan}, ensure_ascii=False
                ),
            },
        ]
        parsed = Interpretation.model_validate(
            extract_json_object(gateway.chat(messages, max_tokens=400))
        )
        return {
            "intent": parsed.intent,
            "patch": parsed.patch.model_dump(mode="json", exclude_unset=True),
            "reply": parsed.reply,
        }
    except (ModelGatewayError, ValueError, KeyError, TypeError, IndexError):
        return None
    finally:
        if owns:
            gateway.close()
