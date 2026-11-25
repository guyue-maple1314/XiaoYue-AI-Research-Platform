"""实验工程师 A2A 服务（FR-19）：Agent Card + run_experiment 技能（异步执行 + 状态查询）。

基于 google a2a-sdk 1.2.2（Starlette + JSONRPC transport）。
编排层通过 robo_scientist.a2a.client 以 A2A 协议调用本服务；消息收发落盘
data/a2a/messages.jsonl（供拓扑 UI 与 TR-10.1 审计）。
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from a2a.helpers.proto_helpers import new_data_part, new_task
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, TaskState
from starlette.applications import Starlette

from mcp_servers.rl_lab.service import RLLabService
from robo_scientist.config import Settings, get_settings
from robo_scientist.planner.schemas import ExperimentDSL

SKILL_RUN_EXPERIMENT = "run_experiment"


def _run_service_sync(service: RLLabService, dsl: ExperimentDSL, overrides: dict[str, Any]) -> Any:  # noqa: ANN401
    """在独立线程的事件循环中执行批量训练（RLLabService.run_dsl 实际为同步计算）。"""
    return asyncio.run(
        service.run_dsl(
            dsl,
            seeds_override=overrides.get("seeds_override"),
            timesteps_override=overrides.get("timesteps_override"),
            eval_episodes=int(overrides.get("eval_episodes", 10)),
            keep_model=False,
        )
    )


def build_agent_card(base_url: str) -> AgentCard:
    return AgentCard(
        name="experiment-engineer",
        description="知机 RoboScientist 实验工程师：接收实验 DSL，批量执行强化学习实验并回传统一产物。",
        version="0.1.0",
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["application/json", "text/plain"],
        default_output_modes=["application/json"],
        supported_interfaces=[
            AgentInterface(url=base_url, protocol_binding="JSONRPC", protocol_version="1.0")
        ],
        skills=[
            AgentSkill(
                id=SKILL_RUN_EXPERIMENT,
                name="运行强化学习实验",
                description="接收 ExperimentDSL（JSON）与可选覆盖参数，执行臂×种子矩阵训练，"
                            "返回 BatchResult（每 run 指标 + 聚合 + 产物路径）",
                tags=["rl", "experiment", "gymnasium", "minigrid"],
                examples=['{"dsl_json": "{...EXP-...}", "overrides": {"timesteps_override": 8000}}'],
                input_modes=["application/json"],
                output_modes=["application/json"],
            )
        ],
    )


class ExperimentAgentExecutor(AgentExecutor):
    """A2A 实验执行器：解析请求 → RLLabService 批量训练 → artifact 回传。"""

    def __init__(self, service: RLLabService, *, data_dir: Path) -> None:
        self.service = service
        self.messages_log = Path(data_dir) / "a2a" / "messages.jsonl"

    def _log_message(self, direction: str, payload: dict[str, Any]) -> None:
        self.messages_log.parent.mkdir(parents=True, exist_ok=True)
        with self.messages_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), "direction": direction, **payload},
                                ensure_ascii=False) + "\n")

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task_id = context.task_id
        context_id = context.context_id
        await event_queue.enqueue_event(
            new_task(task_id=task_id, context_id=context_id, state=TaskState.TASK_STATE_SUBMITTED)
        )
        updater = TaskUpdater(event_queue, task_id, context_id)
        await updater.start_work()

        started = time.time()
        try:
            raw = context.get_user_input()
            request = json.loads(raw)
            dsl = ExperimentDSL.model_validate_json(request["dsl_json"])
            overrides = request.get("overrides") or {}
            self._log_message("in", {
                "task_id": task_id, "context_id": context_id, "exp_id": dsl.id,
                "overrides": overrides,
            })

            # 训练是 CPU 密集同步代码：放到独立线程执行，保持事件循环可响应状态查询
            batch = await asyncio.to_thread(_run_service_sync, self.service, dsl, overrides)
            result = batch.model_dump()
            result["summary_md"] = (Path(batch.summary_dir) / "summary.md").read_text(
                encoding="utf-8"
            ) if batch.summary_dir else ""
            await updater.add_artifact(
                parts=[new_data_part(result, media_type="application/json")],
                name="experiment_result",
            )
            await updater.complete()
            self._log_message("out", {
                "task_id": task_id, "context_id": context_id, "exp_id": dsl.id,
                "status": "completed", "n_runs": batch.n_runs, "n_success": batch.n_success,
                "duration_sec": round(time.time() - started, 1),
            })
        except Exception as exc:  # noqa: BLE001 - 失败以 artifact 回传（客户端按 status 判断）
            error = {"status": "failed", "error": f"{type(exc).__name__}: {exc}",
                     "task_id": task_id}
            await updater.add_artifact(
                parts=[new_data_part(error, media_type="application/json")],
                name="experiment_result",
            )
            await updater.complete()
            self._log_message("out", {
                "task_id": task_id, "context_id": context_id,
                "status": "failed", "error": error["error"],
            })

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        await updater.cancel()


def create_app(
    *,
    host: str = "127.0.0.1",
    port: int = 9990,
    service: RLLabService | None = None,
    data_dir: str | Path | None = None,
) -> Starlette:
    """组装 A2A Starlette 应用（测试可注入 service/data_dir）。"""
    settings: Settings = get_settings()
    card = build_agent_card(f"http://{host}:{port}")
    executor = ExperimentAgentExecutor(
        service or RLLabService(),
        data_dir=Path(data_dir or settings.robo_data_dir),
    )
    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    return Starlette(
        routes=[
            *create_agent_card_routes(card),
            *create_jsonrpc_routes(handler, rpc_url="/"),
        ]
    )


def main() -> None:
    import uvicorn

    settings = get_settings()
    host, port = settings.robo_a2a_host, settings.robo_a2a_port
    uvicorn.run(create_app(host=host, port=port), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()