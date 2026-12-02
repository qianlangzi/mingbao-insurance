from typing import Literal, TypedDict

from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from app.models import COVERAGES

CATALOG_VERSION = "motor-combinations-v1"


def motor_options(insurer=None):
    """These combinations describe editable coverage choices awaiting a formal quote."""
    return [
        {
            "id": f"motor-third-party-{amount}",
            "name": f"交强险 + 三者险 {amount // 10000} 万元",
            "coverages": ["compulsory", "third_party"],
            "coverage_names": [COVERAGES["compulsory"], COVERAGES["third_party"]],
            "third_party_amount": amount,
            "insurer": insurer,
            "price_type": "quote_required",
            "catalog_version": CATALOG_VERSION,
        }
        for amount in (2_000_000, 3_000_000)
    ]


class AdvisorState(TypedDict, total=False):
    intent: Literal["clause", "compare"]
    question: str
    insurer: str | None
    reviewed_only: bool
    include_internal: bool
    result: dict


def init_advisor(knowledge):
    @tool
    def retrieve_policy_clauses(
        question: str, reviewed_only: bool, include_internal: bool
    ) -> dict:
        """检索车险条款并返回可核验的引用，依据不足时拒答。"""
        return knowledge.answer(
            question, reviewed_only=reviewed_only, include_internal=include_internal
        )

    @tool
    def compare_motor_plans(insurer: str | None = None) -> dict:
        """比较车险保障组合，列出险种与保额并标明待报价。"""
        return {
            "answer": "这两种搭配均含交强险和第三者责任险。可按三者保额比较，保费和适用条款以核对车辆后取得的报价和条款为准。",
            "answer_mode": "catalog",
            "sources": [],
            "options": motor_options(insurer),
        }

    def search_clauses(state):
        # 访问范围由应用服务注入，用户问题无法指定内部资料权限。
        arguments = {
            "question": state["question"],
            "reviewed_only": state["reviewed_only"],
            "include_internal": state["include_internal"],
        }
        return {"result": retrieve_policy_clauses.invoke(arguments)}

    def compare_plans(state):
        return {"result": compare_motor_plans.invoke({"insurer": state.get("insurer")})}

    graph = StateGraph(AdvisorState)
    graph.add_node("clause", search_clauses)
    graph.add_node("compare", compare_plans)
    graph.add_conditional_edges(START, lambda state: state["intent"], ["clause", "compare"])
    graph.add_edge("clause", END)
    graph.add_edge("compare", END)
    return graph.compile()
