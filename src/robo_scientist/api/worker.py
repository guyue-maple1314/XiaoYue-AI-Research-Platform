"""后台研究 worker（T15）：顺序执行长任务，事件自动打 thread_id 供 SSE 分流。"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from robo_scientist.orchestrator.events import CURRENT_THREAD, EventBus, EventType
from robo_scientist.orchestrator.runner import ResearchRunner


class ProjectWorker:
    """单 worker 队列：避免并发抢算力/限流；任务状态可查。"""

    def __init__(self, runner: ResearchRunner, *, bus: EventBus | None = None) -> None:
        self.runner = runner
        self.bus = bus or runner.bus
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.status: dict[str, str] = {}
        self.error: dict[str, str] = {}
        self.current = ""
        self._task: asyncio.Task[None] | None = None
        # HITL 审批/恢复走快速通道：不能被其它项目的长实验堵在队列里
        self._fast_tasks: set[asyncio.Task[None]] = set()
        self._fast_active: set[str] = set()

    def start(self) -> ProjectWorker:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="project-worker")
        return self

    async def stop(self) -> None:
        for t in list(self._fast_tasks):
            t.cancel()
        if self._fast_tasks:
            await asyncio.gather(*list(self._fast_tasks), return_exceptions=True)
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def submit(self, job: dict[str, Any]) -> None:
        tid = str(job.get("thread_id", ""))
        self.status[tid] = "queued"
        self.error.pop(tid, None)
        if job.get("action") in ("decide", "resume"):
            task = asyncio.create_task(self._run_fast(job), name=f"hitl-{tid}")
            self._fast_tasks.add(task)
            task.add_done_callback(self._fast_tasks.discard)
            return
        self.queue.put_nowait(job)

    def status_of(self, thread_id: str) -> str:
        return self.status.get(thread_id, "")

    def forget(self, thread_id: str) -> None:
        """清理某线程的排队/错误状态（项目被删除后调用，避免残留脏状态）。"""
        self.status.pop(thread_id, None)
        self.error.pop(thread_id, None)

    async def drain(self) -> None:
        """等待队列与审批快速通道全部处理完（测试/CLI 用）。"""
        await self.queue.join()
        if self._fast_tasks:
            await asyncio.gather(*list(self._fast_tasks), return_exceptions=True)

    async def _run_fast(self, job: dict[str, Any]) -> None:
        """审批/恢复的快速通道：独立 task 执行，不占主队列。"""
        tid = str(job.get("thread_id", ""))
        if tid in self._fast_active:
            # 同一线程重复点击：submit 已把状态置回 queued，这里纠正为 running，
            # 否则界面上整个实验都会显示「排队中」，看起来像卡死。
            self.status[tid] = "running"
            return  # 幂等由 runner.decide 兜底
        self._fast_active.add(tid)
        token = CURRENT_THREAD.set(tid)
        self.status[tid] = "running"
        try:
            await self._execute(job)
            self.status[tid] = "done"
        except Exception as exc:  # noqa: BLE001 - 审批失败不得拖垮 worker
            self.status[tid] = "error"
            self.error[tid] = f"{type(exc).__name__}: {exc}"
            self.bus.emit(
                EventType.ERROR,
                phase=job.get("action", ""),
                message=f"研究任务失败：{self.error[tid]}",
            )
        finally:
            CURRENT_THREAD.reset(token)
            self._fast_active.discard(tid)

    async def _loop(self) -> None:
        while True:
            job = await self.queue.get()
            tid = str(job.get("thread_id", ""))
            self.current = tid
            token = CURRENT_THREAD.set(tid)
            self.status[tid] = "running"
            try:
                await self._execute(job)
                self.status[tid] = "done"
            except Exception as exc:  # noqa: BLE001 - 单任务失败不得拖垮 worker
                self.status[tid] = "error"
                self.error[tid] = f"{type(exc).__name__}: {exc}"
                self.bus.emit(
                    EventType.ERROR,
                    phase=job.get("action", ""),
                    message=f"研究任务失败：{self.error[tid]}",
                )
            finally:
                CURRENT_THREAD.reset(token)
                self.current = ""
                self.queue.task_done()

    async def _execute(self, job: dict[str, Any]) -> None:
        action = job.get("action", "start")
        tid = str(job.get("thread_id", ""))
        if action == "start":
            await self.runner.start(
                str(job.get("question", "")),
                title=job.get("title") or None,
                thread_id=tid or None,
                scenario=str(job.get("scenario", "rl")),
            )
        elif action == "resume":
            await self.runner.resume(tid)
        elif action == "decide":
            await self.runner.decide(
                tid,
                str(job.get("decision", "approve")),
                str(job.get("reason", "")),
                str(job.get("reviewer", "human")),
                apply_to_revisions=bool(job.get("apply_to_revisions", False)),
            )
        else:
            raise ValueError(f"未知任务动作：{action}")
