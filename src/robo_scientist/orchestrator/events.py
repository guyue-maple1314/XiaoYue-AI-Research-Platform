"""事件总线：节点 → CLI / SSE 工作台的统一事件协议（T15 直接订阅）。"""

from __future__ import annotations

import asyncio
import contextvars
import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

# 当前执行线程（T15）：worker 在执行某项目时设置，事件自动携带 thread_id 供 SSE 分流
CURRENT_THREAD: contextvars.ContextVar[str] = contextvars.ContextVar(
    "current_thread", default=""
)


class EventType:
    PHASE_TRANSITION = "phase_transition"
    AGENT_MESSAGE = "agent_message"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    APPROVAL_REQUEST = "approval_request"
    APPROVAL_RESULT = "approval_result"
    HITL = "hitl"
    RUN_METRIC = "run_metric"
    ERROR = "error"


# 阶段（LangGraph 节点名即阶段名）
PHASES = [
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
]


class Event(BaseModel):
    type: str
    phase: str = ""
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    ts: float = Field(default_factory=time.time)


Subscriber = Callable[[Event], None]


class EventBus:
    """进程内同步发布/订阅；另提供 asyncio.Queue 适配异步消费者（SSE）。"""

    def __init__(self) -> None:
        self._subscribers: list[Subscriber] = []
        self.history: list[Event] = []

    def subscribe(self, fn: Subscriber) -> Callable[[], None]:
        self._subscribers.append(fn)

        def _unsub() -> None:
            self._subscribers.remove(fn)

        return _unsub

    def emit(
        self,
        event_type: str,
        *,
        phase: str = "",
        message: str = "",
        data: dict[str, Any] | None = None,
    ) -> Event:
        payload = dict(data or {})
        if not payload.get("thread_id"):
            tid = CURRENT_THREAD.get()
            if tid:
                payload["thread_id"] = tid
        # 中断恢复时 LangGraph 会从头重跑节点，APPROVAL_REQUEST 会被重复发出：
        # 与上一条同类同内容的事件视为同一请求，直接复用（避免消息流与前端误判）。
        if event_type == EventType.APPROVAL_REQUEST:
            for prev in reversed(self.history):
                if prev.type != event_type:
                    break
                if prev.message == message and prev.data == payload:
                    return prev
        event = Event(type=event_type, phase=phase, message=message, data=payload)
        self.history.append(event)
        for fn in list(self._subscribers):
            fn(event)
        return event

    def since(self, index: int) -> list[Event]:
        """从第 index 条起的历史事件（SSE 断线重放）。"""
        return self.history[max(0, index):]

    def phase(self, frm: str, to: str, message: str = "") -> Event:
        return self.emit(
            EventType.PHASE_TRANSITION,
            phase=to,
            message=message,
            data={"from": frm, "to": to},
        )

    def queue_subscriber(self, maxsize: int = 1000) -> asyncio.Queue[Event]:
        """注册一个把事件推入 asyncio.Queue 的订阅，返回队列。"""

        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=maxsize)
        self.subscribe(lambda event: queue.put_nowait(event))
        return queue

    async def await_next(self, queue: asyncio.Queue[Event]) -> Event:  # pragma: no cover
        return await queue.get()

    def phase_sequence(self) -> list[str]:
        return [
            e.data["to"]
            for e in self.history
            if e.type == EventType.PHASE_TRANSITION
        ]

    def clear(self) -> None:
        self.history.clear()
        self._subscribers.clear()
