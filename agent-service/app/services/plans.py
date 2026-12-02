import copy

from app.domain.rules import (
    editable,
    invalidate,
    require,
    validate,
)
from app.models import (
    PlanInput,
)


class PlanService:
    def __init__(self, repo, provider, handoffs):
        self.repo, self.provider, self.handoffs = repo, provider, handoffs

    def plan(self, case_id, actor, data):
        with self.repo.edit(case_id, actor, "plan_updated") as case:
            self.set_plan(case, data)
        return case

    def set_plan(self, case, data):
        editable(case)
        require(case["stage"] != "human", "请先完成人工处理")
        require(case["vehicle_confirmed"], "请先确认车辆信息")
        case["plan"] = data
        case["plan_confirmed"] = False
        invalidate(case)
        case["stage"] = "recommend"
        case["estimate"] = self.provider.quote(case) if self.provider.mode == "demo" else None
        self.repo.event(case, "plan_updated", "方案已更新，等待用户确认")

    def choose(self, case, command):
        action = command.action
        editable(case)
        require(case["vehicle_confirmed"], "请先确认车辆信息")
        if action == "use_last_year":
            require(case["renewal"], "请先查询上年方案")
            case["plan"] = copy.deepcopy(case["renewal"]["plan"])
            case["plan"]["start_date"] = None
            self.repo.message(
                case,
                "assistant",
                "已沿用去年保司、险种与保额。请确认本次起保日后保存并确认方案。",
            )
        elif action == "recommend":
            proposal = {
                "insurer": case["plan"].get("insurer") or "平安",
                "coverages": ["compulsory", "third_party"],
                "third_party_amount": 2000000,
                "start_date": None,
            }
            reason = f"针对这辆{case['vehicle']['seats']}座{case['vehicle']['energy']}家庭自用客车，先提供交强险和第三者责任险组合供选择。三者200万元为待确认的建议保额。"
            if case["plan"].get("damage_amount"):
                proposal["coverages"].append("damage")
                proposal["damage_amount"] = case["plan"]["damage_amount"]
                reason += "车损责任沿用你填写的车辆保额。"
            else:
                reason += "若需要覆盖本车损失，请补充车辆价值并选择车损险。"
            draft = {**case, "plan": proposal}
            estimate = self.provider.quote(draft) if self.provider.mode == "demo" else None
            case["recommendation"] = {
                "plan": proposal,
                "reason": reason,
                "estimate": estimate,
            }
            self.repo.message(
                case,
                "assistant",
                reason + "建议已显示在办理面板，采用后请补充起保日期并核对。",
            )
        elif action == "accept_recommendation":
            require(case.get("recommendation"), "请先获取搭配建议")
            case["plan"] = copy.deepcopy(case["recommendation"]["plan"])
            case["estimate"] = case["recommendation"]["estimate"]
            case["recommendation"] = None
            self.repo.message(
                case,
                "assistant",
                "已采用所选建议，请补充起保日期，保存并核对方案后继续。",
            )
        case["stage"] = "recommend"
        case["plan_confirmed"] = False
        invalidate(case)

    def confirm_plan(self, case, command):
        editable(case)
        require(case["stage"] == "recommend", "当前阶段不能确认方案")
        require(command.reviewed, "请先核对并勾选确认方案", 422)
        case["plan"] = validate(PlanInput, case["plan"])
        case["plan_confirmed"] = True
        invalidate(case)
        case["stage"] = "review" if case["identity_confirmed"] else "identity"
        self.repo.message(
            case,
            "assistant",
            "投保方案已确认。请上传身份证正反面，并核对投保人及被保险人信息。"
            if case["stage"] == "identity"
            else "请重新核对关键信息后报价。",
        )
