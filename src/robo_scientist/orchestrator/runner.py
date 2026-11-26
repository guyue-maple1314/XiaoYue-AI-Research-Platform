"""ResearchRunner：研究线程的启动 / HITL 审批 / 断点续跑 / 状态快照。"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel

from robo_scientist.config import Settings, get_settings
from robo_scientist.memory import ResearchMemory
from robo_scientist.orchestrator.events import EventBus
from robo_scientist.orchestrator.graph import build_graph
from robo_scientist.orchestrator.state import ProjectMeta, ResearchState


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


class ResearchRunner:
    """封装编译后的 LangGraph + SQLite checkpointer + 事件总线。"""

    def __init__(
        self,
        settings: Settings,
        *,
        auto_approve: bool,
        conn: aiosqlite.Connection,
        saver: AsyncSqliteSaver,
        bus: EventBus,
        nodes: dict[str, Any] | None = None,
        memory: ResearchMemory | None = None,
    ) -> None:
        self.settings = settings
        self.auto_approve = auto_approve
        self.conn = conn
        self.saver = saver
        self.bus = bus
        self.memory = memory
        self.graph = build_graph(
            bus, auto_approve=auto_approve, nodes=nodes, checkpointer=saver
        )

    @classmethod
    async def create(
        cls,
        settings: Settings | None = None,
        *,
        auto_approve: bool = False,
        db_path: str | Path | None = None,
        bus: EventBus | None = None,
        nodes: dict[str, Any] | None = None,
        memory: ResearchMemory | None = None,
    ) -> ResearchRunner:
        s = settings or get_settings()
        s.ensure_dirs()
        path = Path(db_path) if db_path else s.robo_data_dir / "db" / "checkpoints.sqlite3"
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(str(path))
        # JsonPlusSerializer + 显式类型白名单：checkpoint 反序列化安全策略在
        # 未来版本将默认阻止未注册自定义类型，这里登记全部 state 领域模型，
        # 避免 resume 被阻断（新增状态模型位于 state.py 即自动纳入）
        import robo_scientist.orchestrator.state as state_mod

        allowed = [
            obj
            for obj in vars(state_mod).values()
            if isinstance(obj, type)
            and issubclass(obj, BaseModel)
            and obj.__module__ == state_mod.__name__
        ]
        serde = JsonPlusSerializer(allowed_msgpack_modules=allowed)
        saver = AsyncSqliteSaver(conn, serde=serde)
        await saver.setup()
        return cls(s, auto_approve=auto_approve, conn=conn, saver=saver,
                   bus=bus or EventBus(), nodes=nodes, memory=memory)

    @staticmethod
    def config_for(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    async def start(
        self,
        question: str,
        *,
        title: str | None = None,
        thread_id: str | None = None,
        scenario: str = "rl",
    ) -> tuple[str, dict[str, Any]]:
        tid = thread_id or f"rs-{uuid.uuid4().hex[:12]}"
        initial = ResearchState(
            meta=ProjectMeta(
                thread_id=tid,
                title=title or question[:30],
                question=question,
                scenario=scenario,  # type: ignore[arg-type]
                created_ts=time.time(),
            ),
            phase="start",
            papers=[],
            evidences=[],
            hypotheses=[],
            runs=[],
            analyses=[],
            reviews=[],
            decision_log=[],
            revision_count=0,
        )
        await self.graph.ainvoke(dict(initial), self.config_for(tid))
        return tid, await self._persist(tid)

    async def decide(
        self,
        thread_id: str,
        decision: str,
        reason: str = "",
        reviewer: str = "human",
        *,
        apply_to_revisions: bool = False,
    ) -> dict[str, Any]:
        """恢复 HITL 中断并注入审批决定。

        幂等：若当前没有待审批中断（重复点击/重复投递），直接返回快照，
        避免二次 resume 报错或触发意外执行。
        """
        snap = await self.snapshot(thread_id)
        if not snap["interrupted"]:
            return snap
        await self.graph.ainvoke(
            Command(
                resume={
                    "decision": decision,
                    "reason": reason,
                    "reviewer": reviewer,
                    "apply_to_revisions": apply_to_revisions,
                }
            ),
            self.config_for(thread_id),
        )
        return await self._persist(thread_id)

    async def resume(self, thread_id: str) -> dict[str, Any]:
        """从最近 checkpoint 继续（进程崩溃/被 kill 后的恢复入口）。"""
        await self.graph.ainvoke(None, self.config_for(thread_id))
        return await self._persist(thread_id)

    async def _persist(self, thread_id: str) -> dict[str, Any]:
        """取快照并（若启用记忆库）落库长记忆。"""
        snap = await self.snapshot(thread_id)
        if self.memory is not None and snap.get("state"):
            self.memory.save_state(thread_id, snap["state"], phase=snap.get("phase"))
        return snap

    async def snapshot(self, thread_id: str) -> dict[str, Any]:
        state = await self.graph.aget_state(self.config_for(thread_id))
        interrupts: list[Any] = []
        for task in state.tasks:
            for item in getattr(task, "interrupts", []) or []:
                interrupts.append(getattr(item, "value", item))
        values = _jsonable(dict(state.values)) if state.values else {}
        return {
            "thread_id": thread_id,
            "phase": values.get("phase"),
            "next": list(state.next or []),
            "interrupted": bool(interrupts),
            "interrupts": interrupts,
            "state": values,
        }

    async def delete_thread(self, thread_id: str) -> bool:
        """删除该线程的全部 checkpoint（项目删除时清理，不存在时无副作用）。"""
        fn = getattr(self.saver, "adelete_thread", None)
        if fn is None:  # pragma: no cover - 旧版 saver 无此接口
            return False
        await fn(thread_id)
        return True

    async def list_threads(self, limit: int = 50) -> list[dict[str, Any]]:
        threads: dict[str, dict[str, Any]] = {}
        async for item in self.saver.alist(None):  # type: ignore[arg-type]
            tid = item.config["configurable"]["thread_id"]
            if tid in threads:
                continue
            threads[tid] = {
                "thread_id": tid,
                "checkpoint_ts": item.checkpoint["ts"] if item.checkpoint else None,
            }
            if len(threads) >= limit:
                break
        return list(threads.values())

    async def close(self) -> None:
        await self.conn.close()
