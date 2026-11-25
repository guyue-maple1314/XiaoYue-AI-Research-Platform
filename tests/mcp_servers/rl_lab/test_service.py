"""批量服务测试：DSL 展开、聚合摘要、端到端小矩阵真训练（TR-8.1 自动化证据）。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import time
from pathlib import Path

from mcp_servers.rl_lab.schemas import RunMetrics, RunResult, RunSpec
from mcp_servers.rl_lab.service import RLLabService, aggregate, expand_dsl, render_summary_md
from robo_scientist.planner.schemas import ArmConfig, Budget, ExperimentDSL


def make_dsl() -> ExperimentDSL:
    return ExperimentDSL(
        id="T8E2E",
        name="batch-e2e",
        env_id="CartPole-v1",
        algorithm="PPO",
        arms=[
            ArmConfig(name="base", role="control",
                      parameters={"n_steps": 128, "batch_size": 64, "learning_rate": 3e-4}),
            ArmConfig(name="lr-low", role="treatment",
                      parameters={"n_steps": 128, "batch_size": 64, "learning_rate": 1e-4}),
        ],
        seeds=[0, 1],
        n_repeats=2,
        primary_metric="mean_return",
        metrics=["mean_return", "success_rate"],
        statistical_tests=["mannwhitneyu"],
        budget=Budget(total_timesteps=400, wallclock_minutes=10, max_runs=8),
    )


def test_expand_dsl_matrix_and_overrides():
    dsl = make_dsl()
    specs = expand_dsl(dsl)
    assert len(specs) == 4  # 2 臂 × 2 种子
    assert specs[0].run_key == "T8E2E/base/seed0"
    assert all(s.threshold == 475.0 for s in specs)

    specs2 = expand_dsl(dsl, seeds_override=[7], timesteps_override=100)
    assert len(specs2) == 2
    assert {s.seed for s in specs2} == {7}
    assert all(s.total_timesteps == 100 for s in specs2)


def _fake_result(arm: str, seed: int, ret: float, ok: bool = True) -> RunResult:
    spec = RunSpec(exp_id="E", arm_name=arm, arm_role="control" if arm == "base" else "treatment",
                   seed=seed, env_id="CartPole-v1", algorithm="PPO", total_timesteps=100)
    return RunResult(
        spec=spec,
        status="success" if ok else "failed",
        metrics=RunMetrics(mean_return=ret, success_rate=0.5),
        error="" if ok else "boom",
    )


def test_aggregate_mean_std_and_failures():
    results = [
        _fake_result("base", 0, 100.0),
        _fake_result("base", 1, 200.0),
        _fake_result("lr-low", 0, 300.0),
        _fake_result("lr-low", 1, 0.0, ok=False),
    ]
    batch = aggregate("E", results, 12.5)
    assert batch.n_runs == 4 and batch.n_success == 3 and batch.n_failed == 1
    base = next(s for s in batch.arm_stats if s.arm_name == "base")
    assert base.metric_mean["mean_return"] == 150.0
    assert base.metric_std["mean_return"] == 70.710678
    low = next(s for s in batch.arm_stats if s.arm_name == "lr-low")
    assert low.metric_mean["mean_return"] == 300.0  # 失败 run 不计入均值
    md = render_summary_md(batch)
    assert "失败运行" in md and "E/lr-low/seed1" in md


async def test_batch_run_end_to_end(tmp_path: Path):
    dsl = make_dsl()
    service = RLLabService(out_root=tmp_path)
    batch = await service.run_dsl(
        dsl, timesteps_override=400, eval_episodes=3, keep_model=False
    )
    assert batch.n_runs == 4
    assert batch.n_success == 4, [r.error for r in batch.results]
    assert len(batch.arm_stats) == 2
    assert (tmp_path / "T8E2E" / "summary.json").exists()
    assert (tmp_path / "T8E2E" / "summary.md").exists()
    lines = (tmp_path / "T8E2E" / "progress.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4
    last = json.loads(lines[-1])
    assert last["done"] == 4 and last["total"] == 4
    assert "T8E2E" in batch.summary_dir


async def test_run_dsl_offloads_blocking_training(tmp_path: Path, monkeypatch) -> None:
    """训练是同步 CPU 密集任务：必须放到线程，事件循环保持可响应。

    回归背景：审批后 execute 节点直接调用同步 SB3 训练，会阻塞 FastAPI 事件循环，
    表现为「点通过没反应、页面刷新卡死、无法创建新项目」。
    """
    import mcp_servers.rl_lab.service as service_mod

    seen: dict[str, str] = {}

    def fake_train(spec, out_root, *, keep_model=True):  # noqa: ANN001
        seen["thread"] = threading.current_thread().name
        time.sleep(0.06)
        return RunResult(
            spec=spec,
            status="success",
            metrics=RunMetrics(mean_return=1.0, success_rate=0.5),
        )

    monkeypatch.setattr(service_mod, "train_and_eval", fake_train)
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.005)

    task = asyncio.create_task(ticker())
    try:
        batch = await RLLabService(out_root=tmp_path).run_dsl(
            make_dsl(), timesteps_override=10, eval_episodes=1, keep_model=False
        )
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    assert batch.n_runs == 4 and batch.n_success == 4
    assert seen["thread"] != threading.main_thread().name
    assert ticks >= 5, f"事件循环被阻塞，仅 tick {ticks} 次"