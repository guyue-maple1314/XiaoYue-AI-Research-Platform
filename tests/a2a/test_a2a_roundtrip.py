"""A2A 实验服务端到端测试（TR-10.1）：卡片发现 → 任务下发 → 轮询 → 结果回传 → 消息审计。"""

from __future__ import annotations

import asyncio
import json
import socket
from pathlib import Path

import uvicorn

from mcp_servers.rl_lab.service import RLLabService
from robo_scientist.a2a.client import call_experiment_task, fetch_agent_card
from robo_scientist.a2a.server import create_app
from robo_scientist.planner.schemas import ArmConfig, Budget, ExperimentDSL


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _mini_dsl() -> ExperimentDSL:
    return ExperimentDSL(
        id="A2A-E2E",
        name="a2a-roundtrip",
        env_id="CartPole-v1",
        algorithm="PPO",
        arms=[
            ArmConfig(name="base", role="control",
                      parameters={"n_steps": 128, "batch_size": 64}),
            ArmConfig(name="lr-low", role="treatment",
                      parameters={"n_steps": 128, "batch_size": 64, "learning_rate": 1e-4}),
        ],
        seeds=[0, 1],
        n_repeats=2,
        primary_metric="mean_return",
        metrics=["mean_return"],
        statistical_tests=["mannwhitneyu"],
        budget=Budget(total_timesteps=300, max_runs=8),
    )


async def test_a2a_roundtrip_and_message_audit(tmp_path: Path):
    port = _free_port()
    service = RLLabService(out_root=tmp_path / "runs")
    app = create_app(host="127.0.0.1", port=port, service=service, data_dir=tmp_path)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    serve_task = asyncio.create_task(server.serve())
    endpoint = f"http://127.0.0.1:{port}"
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.05)
        assert server.started, "uvicorn 未启动"

        # 1) Agent Card 可发现
        card = await fetch_agent_card(endpoint)
        assert card["name"] == "experiment-engineer"
        assert any(s["id"] == "run_experiment" for s in card["skills"])

        # 2) 任务下发 → 轮询 → 结果回传
        progress: list[dict] = []
        result = await call_experiment_task(
            endpoint,
            _mini_dsl().model_dump_json(),
            overrides={"seeds_override": [0], "timesteps_override": 300, "eval_episodes": 2},
            on_progress=progress.append,
            poll_interval_sec=0.5,
        )
        assert result["n_runs"] == 2
        assert result["n_success"] == 2, result.get("results")
        assert result.get("summary_md", "").startswith("# 实验结果摘要")
        assert progress, "至少应有一次状态轮询回调"

        # 3) 消息日志完整（in + out）
        log_path = tmp_path / "a2a" / "messages.jsonl"
        lines = log_path.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 2
        first, last = json.loads(lines[0]), json.loads(lines[-1])
        assert first["direction"] == "in" and first["exp_id"] == "A2A-E2E"
        assert last["direction"] == "out" and last["status"] == "completed"
        assert last["n_success"] == 2
    finally:
        server.should_exit = True
        await asyncio.wait_for(serve_task, timeout=15)