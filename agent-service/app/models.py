import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CN_TZ = timezone(timedelta(hours=8))
PLATE_PATTERN = (
    r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-HJ-NP-Z0-9]{5,6}"
)
VIN_PATTERN = r"[A-HJ-NPR-Z0-9]{17}"
COVERAGES = {
    "compulsory": "交强险",
    "third_party": "第三者责任险",
    "damage": "机动车损失险",
    "driver": "司机责任险",
    "passenger": "乘客责任险",
    "medical": "三者医保外医疗费用责任险",
}
STAGES = {
    "collect": "收集信息",
    "recommend": "智能推荐",
    "identity": "身份材料",
    "review": "报价确认",
    "inspection": "核保补件",
    "payment": "支付",
    "issued": "保单明细",
    "human": "人工接管",
}


def today():
    return datetime.now(CN_TZ).date()


def now():
    return datetime.now(CN_TZ).isoformat(timespec="microseconds")


def normalize_identifier(value: str):
    return re.sub(r"[\s·.]", "", value).upper()


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginInput(Input):
    role: Literal["customer", "salesperson"] = "customer"
    salesperson_id: str = Field(default="S001", pattern=r"^[A-Za-z0-9_-]{1,32}$")


class CreateInput(Input):
    identifier: str = Field(default="", max_length=30)
    category: Literal["auto"] = "auto"

    @field_validator("identifier")
    @classmethod
    def identifier_valid(cls, value):
        value = normalize_identifier(value)
        if value and not (re.fullmatch(PLATE_PATTERN, value) or re.fullmatch(VIN_PATTERN, value)):
            raise ValueError("请输入完整车牌号或17位车架号")
        return value


class VehicleInput(Input):
    plate: str = ""
    vin: str
    owner_name: str = Field(min_length=2, max_length=60)
    brand: str = Field(min_length=2, max_length=80)
    registration_date: date
    use_type: Literal["家庭自用", "营运"]
    vehicle_type: Literal["客车", "货车", "特种车"]
    seats: int = Field(ge=1, le=60)
    energy: Literal["燃油", "纯电", "混动"]
    battery_type: str = Field(default="", max_length=40)
    is_loan: bool
    lender: str = Field(default="", max_length=80)
    is_transfer: bool = False
    transfer_date: date | None = None
    modified: bool = False
    previous_claims: int = Field(ge=0, le=100)
    previous_insurer: str = Field(min_length=1, max_length=80)
    license_valid_until: date

    @field_validator("plate", "vin")
    @classmethod
    def validate_ids(cls, value, info):
        value = normalize_identifier(value)
        if info.field_name == "plate" and not value:
            return value
        if not re.fullmatch(PLATE_PATTERN if info.field_name == "plate" else VIN_PATTERN, value):
            raise ValueError("车牌号或车架号格式不正确")
        return value

    @model_validator(mode="after")
    def validate_vehicle(self):
        if self.registration_date > today():
            raise ValueError("登记日期不能晚于今天")
        if self.license_valid_until < today():
            raise ValueError("行驶证已过有效期，请更新材料")
        if self.energy != "燃油" and not self.battery_type:
            raise ValueError("请确认新能源车辆的电池类型")
        if self.is_loan and not self.lender:
            raise ValueError("请填写贷款机构全称")
        if self.is_transfer and (
            not self.transfer_date or not self.registration_date <= self.transfer_date <= today()
        ):
            raise ValueError("请填写有效的过户日期")
        return self


class IdentityInput(Input):
    owner_id: str = Field(pattern=r"^\d{17}[\dXx]$")
    applicant_name: str = Field(min_length=2, max_length=60)
    applicant_id: str = Field(pattern=r"^\d{17}[\dXx]$")
    insured_name: str = Field(min_length=2, max_length=60)
    insured_id: str = Field(pattern=r"^\d{17}[\dXx]$")
    phone: str = Field(pattern=r"^1[3-9]\d{9}$")
    relation: str = Field(default="", max_length=60)
    insured_relation: str = Field(default="", max_length=60)


Coverage = Literal["compulsory", "third_party", "damage", "driver", "passenger", "medical"]


class PlanInput(Input):
    insurer: Literal["平安", "人保", "太平洋"]
    coverages: list[Coverage] = Field(min_length=1, max_length=6)
    third_party_amount: int | None = Field(default=None, ge=1000000, le=10000000)
    damage_amount: int | None = Field(default=None, ge=1000, le=10000000)
    seat_amount: int | None = Field(default=None, ge=10000, le=1000000)
    medical_amount: int | None = Field(default=None, ge=10000, le=1000000)
    start_date: date
    existing_compulsory_end: date | None = None

    @model_validator(mode="after")
    def validate_plan(self):
        if len(set(self.coverages)) != len(self.coverages):
            raise ValueError("险种不能重复")
        for code, attr, label in [
            ("third_party", "third_party_amount", "三者"),
            ("damage", "damage_amount", "车损"),
            ("driver", "seat_amount", "座位"),
            ("passenger", "seat_amount", "座位"),
            ("medical", "medical_amount", "医保外"),
        ]:
            if code in self.coverages and not getattr(self, attr):
                raise ValueError(f"请明确{label}保额")
        if "medical" in self.coverages and "third_party" not in self.coverages:
            raise ValueError("三者医保外责任需要先选择三者险")
        if not today() <= self.start_date <= today() + timedelta(days=90):
            raise ValueError("起保日须在今天至未来90天内")
        if "compulsory" not in self.coverages and (
            not self.existing_compulsory_end or self.existing_compulsory_end < self.start_date
        ):
            raise ValueError("单商业方案需要核实有效的交强险到期日")
        return self


class MessageInput(Input):
    message: str = Field(min_length=1, max_length=4000)


class ActionInput(Input):
    action: Literal[
        "recommend",
        "accept_recommendation",
        "use_last_year",
        "confirm_plan",
        "confirm_info",
        "quote",
        "resubmit",
        "create_payment",
        "cancel_payment",
        "verify_payment",
        "handoff",
        "resume",
        "reopen_plan",
    ]
    reviewed: bool = False
    reason: str = Field(default="", max_length=1000)
    scenario: Literal["normal", "inspection", "rejected"] = "normal"


class BatchInput(Input):
    case_ids: list[str] = Field(min_length=1, max_length=30)
    command: ActionInput


class BatchPrepareInput(Input):
    case_ids: list[str] = Field(min_length=1, max_length=30)
    operation: Literal["lookup_renewal", "confirm_vehicle", "save_plan", "confirm_identity"]
    reviewed: bool = False
    plan: PlanInput | None = None


class BatchCreateInput(Input):
    identifiers: list[str] = Field(min_length=1, max_length=30)


class ResolveInput(Input):
    note: str = Field(min_length=2, max_length=1000)


class PaymentInput(Input):
    token: str = Field(min_length=20, max_length=200)


class OfflinePaymentInput(Input):
    reference: str = Field(min_length=4, max_length=64)
