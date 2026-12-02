"""迁移课程 StateGraph 的路由结构，以持久化出单状态作为执行边界。"""

import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.intent_router import (
    FIELD_NAMES,
    describe_plan,
    parse_message,
    pending_fields,
)
from app.agents.llm import interpret
from app.core.exceptions import ApplicationError
from app.domain.presenters import public_case
from app.domain.rules import editable, invalidate, validate
from app.models import PLATE_PATTERN, ActionInput, PlanInput


class AgentState(TypedDict, total=False):
    actor: dict
    case: dict
    message: str
    route: dict
    reply: str
    sources: list


def init_motor_agent(workflow, plans, handoffs, knowledge, settings, gateway):
    def route_node(state):
        route = parse_message(state["message"], state["case"])
        if route["intent"] == "knowledge" and any(
            word in state["message"] for word in ("改成", "调整为", "增加", "取消")
        ):
            route = (
                interpret(settings, state["message"], state["case"]["plan"], gateway) or route
            )
        return {"route": route}

    def respond_node(state):
        case, route = state["case"], state["route"]
        intent = route["intent"]
        sources = []
        if intent == "handoff":
            handoffs.open(case, route["reason"])
            return {
                "reply": "自动办理已暂停。可在右侧查看人工工单，业务员处理后继续。",
                "sources": [],
            }
        if case["stage"] == "human":
            return {"reply": "当前会话由人工接管，工单处理后继续办理。", "sources": []}
        if intent == "greeting":
            reply = "你好，我可以协助办理车险、调整方案和解释出单术语。你的车辆资料和当前进度都会保存在这条会话。"
        elif intent == "clarify":
            reply = route["reply"]
        elif intent == "renewal":
            if case["renewal"] and case["vehicle_confirmed"]:
                workflow.apply_action(case, ActionInput(action="use_last_year"))
                reply = "已带入去年方案。请确认本次起保日，保存方案后继续。"
            else:
                reply = "请先用车牌或车架号查询上年记录，并核对车辆信息，再沿用去年方案。"
        elif intent == "recommendation":
            try:
                workflow.apply_action(case, ActionInput(action="recommend"))
                reply = "已按车辆信息准备一套待确认建议，包含保司、险种、建议保额和预计费用。请在办理面板查看并选择是否采用。"
            except ApplicationError as exc:
                reply = exc.message
        elif intent == "plan":
            try:
                editable(case)
                if not case["vehicle_confirmed"]:
                    reply = (
                        "已收到你的投保意向。请先在办理面板上传并确认车辆资料，然后保存投保方案。"
                    )
                else:
                    plan = {**case["plan"], **route["patch"]}
                    fields = pending_fields(plan)
                    if fields:
                        # 提案允许缺项，实际确认和报价必须通过完整的 PlanInput 校验。
                        require_valid_draft(plan)
                        case["plan"] = plan
                        case["pending_fields"] = fields
                        case["plan_confirmed"] = False
                        case["estimate"] = None
                        invalidate(case)
                        case["stage"] = "recommend"
                        reply = (
                            describe_plan(plan)
                            + "请补充："
                            + "、".join(FIELD_NAMES[k] for k in fields[:3])
                            + "。"
                        )
                    else:
                        plans.set_plan(case, validate(PlanInput, plan))
                        case["pending_fields"] = []
                        reply = describe_plan(plan) + "已更新待确认方案，请核对后点击确认。"
            except ApplicationError as exc:
                reply = exc.message
        else:
            answer = knowledge.answer(
                state["message"], include_internal=state["actor"]["role"] == "salesperson"
            )
            reply, sources = answer["answer"], answer["sources"]
        return {"reply": reply, "sources": sources}

    builder = StateGraph(AgentState)
    builder.add_node("route", route_node)
    builder.add_node("respond", respond_node)
    builder.add_edge(START, "route")
    builder.add_edge("route", "respond")
    builder.add_edge("respond", END)
    return builder.compile()


def require_valid_draft(plan):
    allowed_codes = {
        "compulsory",
        "third_party",
        "damage",
        "driver",
        "passenger",
        "medical",
    }
    coverages = plan.get("coverages", [])
    if not isinstance(coverages, list) or any(c not in allowed_codes for c in coverages):
        raise ApplicationError("这组险种需要人工确认")
    if plan.get("insurer") and plan["insurer"] not in ("平安", "人保", "太平洋"):
        raise ApplicationError("当前支持平安、人保和太平洋，其他保司可转人工确认")
    for key in ("third_party_amount", "damage_amount", "seat_amount", "medical_amount"):
        if plan.get(key) is not None and (type(plan[key]) is not int or plan[key] <= 0):
            raise ApplicationError("请提供有效的整数保额（元）")


class ChatService:
    def __init__(self, repo, graph):
        self.repo, self.graph = repo, graph

    def chat(self, case_id, actor, message):
        original = self.repo.get(case_id, actor)
        plates = list(dict.fromkeys(re.findall(PLATE_PATTERN, message.upper())))
        routed = []
        for plate in plates:
            if plate != original["vehicle"].get("plate"):
                if (
                    not original["vehicle"].get("plate")
                    and not original["vehicle"].get("vin")
                    and not routed
                ):
                    with self.repo.edit(case_id, actor, "vehicle_identified") as empty:
                        empty["vehicle"]["plate"] = plate
                        empty["title"] = plate
                    original = self.repo.get(case_id, actor)
                else:
                    routed.append(self.repo.create(actor, plate)["id"])
        target = routed[0] if routed else case_id
        with self.repo.edit(target, actor, "case_conversation") as case:
            self.repo.message(case, "user", message)
            result = self.graph.invoke({"case": case, "message": message, "actor": actor})
            reply = result["reply"]
            if routed:
                reply = f"已为新的车牌分别建立会话，当前办理 {case['title']}。\n" + reply
            self.repo.message(case, "assistant", reply, result.get("sources"))
        return {
            "case": public_case(case),
            "case_ids": list(dict.fromkeys([case_id] + routed)),
            "reply": reply,
        }
