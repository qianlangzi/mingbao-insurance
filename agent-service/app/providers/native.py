"""Real capabilities backed by the local database, a rating engine and a vision model.

Nothing here fabricates business data:
- OCR reads the uploaded image with a multimodal model and refuses to guess blank fields.
- Renewal reads this system's own issued history and returns 404 when there is none.
- Premiums come from a versioned rate table; underwriting from explicit rules.
- Payments are recorded as offline collections with an operator and a voucher number.
"""

import secrets
import typing
from datetime import date as date_type
from uuid import uuid4

from app.core.exceptions import ApplicationError
from app.domain.rating import RatingEngine, load_rate_table
from app.domain.underwriting import evaluate
from app.models import IdentityInput, VehicleInput, now
from app.providers.model_gateway import ModelGatewayError, extract_json_object

OCR_PROMPTS = {
    "license_front": (
        "这是中国大陆机动车行驶证正页照片。请只输出 JSON 对象，不要输出解释。"
        "字段：plate(车牌号，含省份简称)、vin(17位车架号)、owner_name(所有人)、"
        "brand(品牌型号)、registration_date(注册日期YYYY-MM-DD)、"
        "use_type(使用性质，只能是 家庭自用 或 营运)、"
        "vehicle_type(车辆类型，只能是 客车/货车/特种车)、"
        "energy(能源类型，只能是 燃油/纯电/混动)、"
        "license_valid_until(行驶证有效期至YYYY-MM-DD)。"
        "识别不清或图片中没有的字段，值必须是空字符串，严禁猜测或补全。"
    ),
    "license_back": (
        "这是中国大陆机动车行驶证副页照片。请只输出 JSON 对象，不要输出解释。"
        "字段：seats(核定载人数，整数)、license_valid_until(检验有效期至YYYY-MM-DD)、"
        "vin(车架号，如可见)。识别不清的字段值必须是空字符串，严禁猜测。"
    ),
    "id_front": (
        "这是中国大陆居民身份证人像面照片。请只输出 JSON 对象，不要输出解释。"
        "字段：applicant_name(姓名)、applicant_id(18位公民身份号码)。"
        "识别不清的字段值必须是空字符串，严禁猜测或补全。"
    ),
    "id_back": (
        "这是中国大陆居民身份证国徽面照片。请只输出 JSON 对象，不要输出解释。"
        "字段：valid_until(有效期截止YYYY-MM-DD，长期有效输出 长期)。"
        "识别不清的字段值必须是空字符串。"
    ),
}

MIME_TYPES = {
    "license_front": "image/jpeg",
    "license_back": "image/jpeg",
    "id_front": "image/jpeg",
    "id_back": "image/jpeg",
}


def _allowed(annotation):
    origin = typing.get_origin(annotation)
    if origin is typing.Literal:
        return set(typing.get_args(annotation))
    if origin is typing.Union or str(origin) == "<class 'types.UnionType'>":
        for arg in typing.get_args(annotation):
            if arg is not type(None):
                return _allowed(arg)
    return None


def _coerce(annotation, value):
    """Convert a model output value into the field type, or drop it."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in ("null", "none", "未知", "无", "n/a", "nan"):
        return None
    choices = _allowed(annotation)
    if choices is not None:
        return text if text in choices else None
    origin = typing.get_origin(annotation)
    if origin is typing.Union or str(origin) == "<class 'types.UnionType'>":
        args = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        return _coerce(args[0], value) if args else None
    if annotation in (str,):
        return text[:200]
    if annotation is date_type:
        try:
            return date_type.fromisoformat(text[:10]).isoformat()
        except ValueError:
            return None
    if annotation is int:
        try:
            return int(float(text))
        except ValueError:
            return None
    if annotation is bool:
        return text.lower() in ("true", "1", "yes", "是")
    return None


def clean_fields(payload, model):
    """Keep only fields the input model accepts and that pass type coercion."""
    if not isinstance(payload, dict):
        return {}
    cleaned = {}
    for name, field in model.model_fields.items():
        if name not in payload:
            continue
        value = _coerce(field.annotation, payload[name])
        if value is not None:
            cleaned[name] = value
    return cleaned


class NativeProvider:
    """Full business flow without an external gateway."""

    mode = "native"

    def __init__(self, settings, gateway=None, repo=None):
        self.settings = settings
        self.gateway = gateway
        self.repo = repo
        self.rating = RatingEngine(load_rate_table(settings.rate_table))

    def close(self):
        pass

    # --- documents -----------------------------------------------------------
    def ocr(self, kind, content, case):
        if kind not in OCR_PROMPTS:
            return {"fields": {}, "needs_review": True, "source": "manual"}
        if not self.settings.ocr_enabled or self.gateway is None:
            return {"fields": {}, "needs_review": True, "source": "manual"}
        try:
            raw = self.gateway.vision(
                OCR_PROMPTS[kind], content, MIME_TYPES.get(kind, "image/jpeg")
            )
            payload = extract_json_object(raw)
        except (ModelGatewayError, ValueError) as exc:
            raise ApplicationError(
                "证件识别服务暂时不可用，请手动填写并核对信息后继续", 502, "OCR_UNAVAILABLE"
            ) from exc
        model = VehicleInput if kind.startswith("license") else IdentityInput
        fields = clean_fields(payload, model)
        if kind == "id_back":
            # The validity belongs to the document, rather than the applicant.
            # DocumentService retains OCR fields in document metadata.
            validity = payload.get("valid_until")
            if validity == "长期":
                fields["valid_until"] = validity
            else:
                validity = _coerce(date_type, validity)
                if validity:
                    fields["valid_until"] = validity
        if kind == "license_back":
            # 副页的“检验有效期”不是行驶证有效期，不能覆盖正页识别的结果。
            fields.pop("license_valid_until", None)
        return {
            "fields": fields,
            "needs_review": True,
            "source": self.settings.ocr_model,
            "recognized": sorted(fields),
        }

    # --- renewal -------------------------------------------------------------
    def renewal(self, identifier, actor):
        history = self.repo.issued_history(identifier, actor) if self.repo else None
        if not history or not history.get("policy"):
            raise ApplicationError(
                "本系统没有该车的投保记录。新客户请上传行驶证正副页，按新保办理。", 404
            )
        policy = history["policy"]
        vehicle = {**policy["vehicle"]}
        plan = {**policy["plan"], "start_date": None}
        return {
            "vehicle": vehicle,
            "plan": plan,
            "previous_policy_number": policy["number"],
            "expires_on": str(policy["expires_at"])[:10],
            "ncd": f"上年出险 {int(vehicle.get('previous_claims') or 0)} 次",
            "documents_verified": bool(history.get("documents")),
            "source": "local-history",
        }

    # --- rating --------------------------------------------------------------
    def quote(self, case):
        if not case.get("vehicle") or not case.get("plan"):
            raise ApplicationError("车辆或方案资料不完整，无法计算保费", 422)
        quote = self.rating.quote(case)
        quote["demo"] = False
        return quote

    # --- underwriting --------------------------------------------------------
    def underwrite(self, case, scenario):
        result = evaluate(case)
        result["demo"] = False
        return result

    # --- payment -------------------------------------------------------------
    def create_payment(self, case):
        mode = self.settings.payment_mode
        if mode == "disabled":
            raise ApplicationError(
                "在线支付尚未接入。请联系业务员线下收款后，由业务员登记收款凭证。", 503
            )
        return {
            "id": "CO" + uuid4().hex[:12].upper(),
            "case_id": case["id"],
            "quote_id": case["quote"]["id"],
            "amount_cents": case["quote"]["total_cents"],
            "status": "pending",
            "token": secrets.token_urlsafe(24),
            "provider_paid": False,
            "mode": mode,
            "collector": self.settings.payment_collector,
            "url": "",
            "created_at": now(),
        }

    def payment_status(self, case):
        payment = case["payment"]
        return {
            "id": payment["id"],
            "quote_id": payment["quote_id"],
            "status": "paid" if payment.get("provider_paid") else "pending",
            "amount_cents": payment["amount_cents"],
            "reference": payment.get("reference", ""),
        }

    def cancel_payment(self, case):
        payment = case["payment"]
        if payment.get("provider_paid"):
            raise ApplicationError("该订单已登记收款，无法取消。请走人工退费流程。", 409)
        return {"id": payment["id"], "status": "cancelled"}

    def record_payment(self, case, reference, actor):
        payment = case["payment"]
        if payment.get("provider_paid"):
            return payment
        if not reference or len(reference.strip()) < 4:
            raise ApplicationError("请填写可核对的收款凭证号（至少 4 位）", 422)
        return {
            **payment,
            "provider_paid": True,
            "status": "paid",
            "reference": reference.strip()[:64],
            "collector": self.settings.payment_collector,
            "recorded_by": actor.get("name") or actor.get("salesperson_id") or actor["id"],
            "recorded_at": now(),
            "paid_at": now(),
        }

    # --- issuing -------------------------------------------------------------
    def issue_policy(self, case):
        stamp = case["payment"].get("paid_at") or now()
        day = stamp[:10].replace("-", "")
        serial = uuid4().hex[:6].upper()
        return {
            "number": f"{self.settings.policy_prefix}{day}{serial}",
            "issued_at": now(),
            "issuer": self.settings.policy_issuer,
            "rate_version": case["quote"].get("rate_version", ""),
            "demo": False,
        }

    # --- handoff -------------------------------------------------------------
    def handoff(self, case, reason):
        return {
            "id": "WO" + uuid4().hex[:10].upper(),
            "status": "open",
            "reason": reason,
            "created_at": now(),
            "owner": case["salesperson_id"],
        }
