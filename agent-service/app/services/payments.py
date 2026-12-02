import copy
import secrets
from datetime import date, timedelta

from app.domain.rules import (
    add_year,
    require,
    valid_quote,
)
from app.models import (
    now,
)


class PaymentService:
    def __init__(self, repo, provider):
        self.repo, self.provider = repo, provider

    def create_payment(self, case, command):
        require(
            case["stage"] == "payment" and case["underwriting"]["status"] == "approved",
            "核保通过后才能创建支付订单",
        )
        if not case["payment"]:
            valid_quote(case["quote"])
            payment = self.provider.create_payment(case)
            require(
                payment.get("amount_cents") == case["quote"]["total_cents"]
                and payment.get("quote_id") == case["quote"]["id"],
                "支付订单与报价不一致",
                502,
            )
            require(
                isinstance(payment.get("id"), str) and isinstance(payment.get("url"), str),
                "支付服务返回缺少订单或链接",
                502,
            )
            if self.provider.mode == "http":
                require(
                    payment["url"].startswith("https://"),
                    "支付服务必须提供 HTTPS 地址",
                    502,
                )
            case["payment"] = payment
            self.repo.message(
                case,
                "assistant",
                "支付订单已创建。请在收银台完成支付，返回后点击核验支付并出单。",
            )

    def cancel_payment(self, case, command):
        require(case["stage"] == "payment" and case["payment"], "没有可取消的待支付订单")
        result = self.provider.cancel_payment(case)
        require(
            result.get("status") == "cancelled" and result.get("id") == case["payment"]["id"],
            "订单已支付或无法取消，请先核验支付状态",
        )
        case.setdefault("cancelled_payments", []).append({"id": case["payment"]["id"], "at": now()})
        case["payment"] = None
        case["quote"] = None
        case["underwriting"] = None
        case["stage"] = "review"
        self.repo.message(case, "assistant", "未支付订单已取消，可以重新报价或调整方案。")

    def record_offline_payment(self, case_id, actor, reference):
        """Register a real offline collection: who collected, voucher number, amount."""
        require(actor["role"] == "salesperson", "仅业务员可以登记收款凭证", 403)
        require(
            hasattr(self.provider, "record_payment"),
            "当前提供商不支持线下收款登记",
            409,
        )
        with self.repo.edit(case_id, actor, "offline_payment_recorded") as case:
            require(case["stage"] in ("payment", "issued") and case["payment"], "没有待收款订单")
            valid_quote(case["quote"])
            case["payment"] = self.provider.record_payment(case, reference, actor)
            self.repo.event(
                case, "offline_payment_recorded", f"收款凭证 {case['payment']['reference']}"
            )
            self.repo.message(case, "assistant", "收款凭证已登记。请核验支付并生成确认书。")
        return case

    def verify_payment(self, case, command):
        if case["stage"] == "issued" and case["policy"]:
            return
        require(case["stage"] == "payment" and case["payment"], "请先创建支付订单")
        status = self.provider.payment_status(case)
        require(status.get("status") == "paid", "尚未核验到支付成功，请完成支付后重试")
        require(
            status.get("id") == case["payment"]["id"]
            and status.get("quote_id") == case["quote"]["id"]
            and (status.get("amount_cents") == case["quote"]["total_cents"]),
            "支付核验金额或订单不匹配",
            502,
        )
        result = self.provider.issue_policy(case)
        require(bool(result.get("number")), "保司尚未返回保单号，请稍后重新核验", 502)
        start = date.fromisoformat(case["plan"]["start_date"])
        case["payment"]["status"] = "paid"
        case["policy"] = {
            **result,
            "identity": copy.deepcopy(case["identity"]),
            "vehicle": copy.deepcopy(case["vehicle"]),
            "plan": copy.deepcopy(case["plan"]),
            "quote": copy.deepcopy(case["quote"]),
            "payment": {
                "collector": case["payment"].get("collector", ""),
                "reference": case["payment"].get("reference", ""),
                "amount_cents": case["payment"]["amount_cents"],
                "paid_at": case["payment"].get("paid_at", ""),
                "recorded_by": case["payment"].get("recorded_by", ""),
            },
            "effective_at": start.isoformat() + "T00:00:00+08:00",
            "expires_at": (add_year(start) - timedelta(days=1)).isoformat() + "T23:59:59+08:00",
            "maintenance": [
                "本页为演示保单明细，不产生保险保障。"
                if self.provider.mode == "demo"
                else "保障责任以保险公司签发保单及对应条款为准。",
                "车辆、使用性质或联系方式发生变化时，请联系归属业务员办理信息变更。",
                "请保留支付凭证及保单编号，理赔与批改通过保司正式渠道办理。",
            ],
            "salesperson_id": case["salesperson_id"],
        }
        case["stage"] = "issued"
        self.repo.message(
            case,
            "assistant",
            f"支付已核验，保单 {result['number']} 已生成。可以查看并下载保单明细。",
        )

    def complete_demo_payment(self, case_id, actor, token):
        require(self.provider.mode == "demo", "此接口只用于演示支付", 404)
        with self.repo.edit(case_id, actor, "demo_payment_recorded") as case:
            require(
                case["stage"] in ("payment", "issued") and case["payment"],
                "未找到支付订单",
            )
            require(
                secrets.compare_digest(case["payment"]["token"], token),
                "支付凭证无效",
                403,
            )
            if not case["payment"]["provider_paid"]:
                valid_quote(case["quote"])
                case["payment"]["provider_paid"] = True
                self.repo.event(case, "demo_payment_paid", "演示收银台支付成功，等待服务端核验")
        return case
