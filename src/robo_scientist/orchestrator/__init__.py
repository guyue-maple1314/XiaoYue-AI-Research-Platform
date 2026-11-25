"""LangGraph 科研流水线：状态模型、事件总线、节点与图组装。"""

from robo_scientist.orchestrator.events import Event, EventBus, EventType
from robo_scientist.orchestrator.nodes import StubNodes
from robo_scientist.orchestrator.runner import ResearchRunner
from robo_scientist.orchestrator.state import ResearchState

__all__ = [
    "Event",
    "EventBus",
    "EventType",
    "RealNodes",
    "ResearchRunner",
    "ResearchState",
    "StubNodes",
]


def __getattr__(name: str):
    """RealNodes 惰性导出：其依赖 agents 包，而 agents 又依赖本包 events，
    直接在 __init__ 顶层导入会形成循环导入。"""
    if name == "RealNodes":
        from robo_scientist.orchestrator.real_nodes import RealNodes

        return RealNodes
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
