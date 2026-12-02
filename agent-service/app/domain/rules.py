from datetime import datetime

from pydantic import ValidationError

from app.core.exceptions import ApplicationError
from app.models import CN_TZ, COVERAGES, IdentityInput, PlanInput, VehicleInput


def require(condition, message, status=409):
    if not condition:
        raise ApplicationError(message, status)


def validate(model, value):
    try:
        return model.model_validate(value).model_dump(mode="json")
    except ValidationError as exc:
        raise ApplicationError(
            "；".join(e["msg"].removeprefix("Value error, ") for e in exc.errors()), 422
        ) from exc


def add_year(value):
    try:
        return value.replace(year=value.year + 1)
    except ValueError:
        return value.replace(year=value.year + 1, day=28)


def editable(case):
    require(
        not case["payment"] and not case["policy"],
        "支付订单已创建，资料已锁定。如需调整，请联系人工处理订单。",
    )


def invalidate(case):
    case["info_confirmed"] = False
    case["quote"] = None
    case["underwriting"] = None


def stage_or_resume(case, stage):
    if case["stage"] == "human":
        case["handoff"]["resume_stage"] = stage
    else:
        case["stage"] = stage


def ready(case):
    require(
        case["vehicle_confirmed"] and case["plan_confirmed"] and case["identity_confirmed"],
        "车辆、方案或身份资料尚未确认",
    )
    validate(VehicleInput, case["vehicle"])
    validate(IdentityInput, case["identity"])
    validate(PlanInput, case["plan"])
    require(
        case["renewal"] or all(k in case["documents"] for k in ("license_front", "license_back")),
        "缺少行驶证影像",
    )
    require(all(k in case["documents"] for k in ("id_front", "id_back")), "缺少身份证影像")
    require(
        not case["vehicle"]["is_transfer"] or "transfer_proof" in case["documents"],
        "过户车辆需要过户凭证",
    )
    require(
        case["vehicle"]["use_type"] == "家庭自用"
        and case["vehicle"]["vehicle_type"] == "客车"
        and not case["vehicle"]["modified"],
        "该车辆需要专项承保接口；当前自动出单支持家庭自用客车",
    )


def valid_quote(quote):
    try:
        require(bool(quote["id"]) and bool(quote["items"]), "报价缺少编号或明细", 502)
        values = [quote[k] for k in ("premium_cents", "tax_cents", "total_cents")]
        require(all(type(v) is int and v >= 0 for v in values), "报价金额格式错误", 502)
        require(
            all(
                type(i["premium_cents"]) is int and i["premium_cents"] >= 0 for i in quote["items"]
            ),
            "险种价格错误",
            502,
        )
        require(all(i["code"] in COVERAGES for i in quote["items"]), "报价包含未知险种", 502)
        require(
            sum(i["premium_cents"] for i in quote["items"]) == quote["premium_cents"]
            and quote["premium_cents"] + quote["tax_cents"] == quote["total_cents"] > 0,
            "报价合计不一致",
            502,
        )
        expires = datetime.fromisoformat(quote["expires_at"])
        require(
            expires.tzinfo is not None and expires > datetime.now(CN_TZ),
            "报价已过期，请重新报价",
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ApplicationError("保司报价返回格式错误", 502) from exc
