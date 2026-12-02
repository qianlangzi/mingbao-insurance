from app.domain.rules import ready, require, valid_quote


class QuoteService:
    def __init__(self, repo, provider, handoffs):
        self.repo, self.provider, self.handoffs = repo, provider, handoffs

    def confirm_info(self, case, command):
        require(case["stage"] == "review", "请先完成方案与身份材料")
        require(command.reviewed, "请勾选确认已核对关键信息", 422)
        ready(case)
        case["info_confirmed"] = True
        self.repo.message(case, "assistant", "关键信息已确认，可以点击报价。")

    def quote(self, case, command):
        require(
            case["stage"] in ("review", "inspection", "payment") and (not case["payment"]),
            "当前阶段不能重新报价",
        )
        require(case["info_confirmed"], "请先确认关键信息")
        ready(case)
        quote = self.provider.quote(case)
        valid_quote(quote)
        require(
            sorted(i["code"] for i in quote["items"]) == sorted(case["plan"]["coverages"]),
            "报价险种与确认方案不一致",
            502,
        )
        case["quote"] = quote
        self.underwrite(case, command.scenario)

    def resubmit(self, case, command):
        require(case["stage"] == "inspection", "当前无需重新核保")
        require(
            any(k in case["documents"] for k in ("inspection_photo", "inspection_video")),
            "请先上传检车照片或验车视频",
        )
        valid_quote(case["quote"])
        self.underwrite(case, case.get("underwriting_scenario", "inspection"))

    def underwrite(self, case, scenario):
        result = self.provider.underwrite(case, scenario)
        require(
            result.get("status") in ("approved", "needs_material", "rejected"),
            "核保服务返回未知状态",
            502,
        )
        case["underwriting"] = result
        case["underwriting_scenario"] = scenario
        if result["status"] == "approved":
            case["stage"] = "payment"
            self.repo.message(
                case,
                "assistant",
                "报价完成，核保已通过。请核对逐项费用，确认后前往支付。",
            )
        elif result["status"] == "needs_material":
            case["stage"] = "inspection"
            self.repo.message(case, "assistant", result.get("reason", "请补充验车材料"))
        else:
            case["stage"] = "review"
            self.handoffs.open(case, result.get("reason", "核保未通过，请人工处理"))
