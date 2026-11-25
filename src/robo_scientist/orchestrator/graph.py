"""LangGraph 状态图组装：线性科研流水线 + HITL 审批分支 + 审稿迭代回路。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from robo_scientist.orchestrator.events import EventBus
from robo_scientist.orchestrator.nodes import StubNodes
from robo_scientist.orchestrator.state import ResearchState

NodeFn = Callable[..., Any]

MAX_REVIEW_REVISIONS = 2  # 审稿修订循环上限：防止"改动-重跑"无限消耗实验预算


def route_after_approval(state: ResearchState) -> Literal["execute", "plan"]:
    approval = state.get("approval")
    if approval and approval.decision == "approve":
        return "execute"
    return "plan"  # reject → 回方案修订


def route_after_review(state: ResearchState) -> Literal["write", "plan"]:
    reviews = state.get("reviews", [])
    last = reviews[-1] if reviews else None
    if last and last.decision == "approve":
        return "write"
    # 修订预算用尽：带审稿意见收尾（报告如实呈现未完全通过评审），避免无限循环
    if state.get("revision_count", 0) >= MAX_REVIEW_REVISIONS:
        return "write"
    return "plan"  # revise / reject → 重新设计方案


def build_graph(
    bus: EventBus,
    *,
    auto_approve: bool = False,
    nodes: dict[str, NodeFn] | None = None,
    checkpointer: Any = None,
) -> Any:
    """编译研究流水线。

    intake→search→read→hypothesize→plan→approve(HITL)→execute→analyze
    →review↔(revise→plan)→write→archive
    """

    nd = nodes or StubNodes(bus, auto_approve=auto_approve).as_dict()
    graph = StateGraph(ResearchState)
    for name in (
        "intake",
        "search",
        "read",
        "hypothesize",
        "plan",
        "approve",
        "execute",
        "analyze",
        "review",
        "write",
        "archive",
    ):
        graph.add_node(name, nd[name])

    graph.add_edge(START, "intake")
    graph.add_edge("intake", "search")
    graph.add_edge("search", "read")
    graph.add_edge("read", "hypothesize")
    graph.add_edge("hypothesize", "plan")
    graph.add_edge("plan", "approve")
    graph.add_conditional_edges(
        "approve",
        route_after_approval,
        {"execute": "execute", "plan": "plan"},
    )
    graph.add_edge("execute", "analyze")
    graph.add_edge("analyze", "review")
    graph.add_conditional_edges(
        "review",
        route_after_review,
        {"write": "write", "plan": "plan"},
    )
    graph.add_edge("write", "archive")
    graph.add_edge("archive", END)
    return graph.compile(checkpointer=checkpointer)
