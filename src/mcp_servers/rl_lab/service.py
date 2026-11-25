"""RL 实验批量服务（FR-16/17）：ExperimentDSL → run 矩阵（臂 × 种子）→ 聚合摘要。

进度事件以 JSONL 追加落盘（progress.jsonl），供前端 SSE（T15）与恢复场景消费。
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path

from mcp_servers.rl_lab.runner import threshold_for, train_and_eval
from mcp_servers.rl_lab.schemas import ArmStats, BatchResult, RunResult, RunSpec
from robo_scientist.config import Settings, get_settings
from robo_scientist.planner.schemas import ExperimentDSL

METRIC_COLUMNS = ("success_rate", "mean_return", "return_std", "episode_length_mean", "steps_to_threshold")


def expand_dsl(
    dsl: ExperimentDSL,
    *,
    seeds_override: list[int] | None = None,
    timesteps_override: int | None = None,
    eval_episodes: int = 20,
) -> list[RunSpec]:
    """把 DSL 展开成 run 矩阵：每个（臂 × 种子）一个 RunSpec。"""
    seeds = list(seeds_override) if seeds_override else list(dsl.seeds)
    specs: list[RunSpec] = []
    for arm in dsl.arms:
        reward_variant = str(arm.parameters.get("reward_variant", "dense"))
        for seed in seeds:
            specs.append(
                RunSpec(
                    exp_id=dsl.id,
                    arm_name=arm.name,
                    arm_role=arm.role,
                    seed=seed,
                    env_id=dsl.env_id,
                    algorithm=dsl.algorithm,
                    parameters=dict(arm.parameters),
                    total_timesteps=timesteps_override or dsl.budget.total_timesteps,
                    n_envs=int(arm.parameters.get("n_envs", 1)),
                    eval_episodes=eval_episodes,
                    metrics=list(dsl.metrics),
                    threshold=threshold_for(dsl.env_id),
                    reward_variant=reward_variant,
                    notes=arm.notes,
                )
            )
    return specs


def aggregate(exp_id: str, results: list[RunResult], duration_sec: float) -> BatchResult:
    """按臂聚合跨种子均值/标准差（跳过失败 run 与空指标）。"""
    arm_stats: list[ArmStats] = []
    arm_names = list(dict.fromkeys(r.spec.arm_name for r in results))
    for arm in arm_names:
        runs = [r for r in results if r.spec.arm_name == arm]
        ok = [r for r in runs if r.status == "success"]
        means: dict[str, float] = {}
        stds: dict[str, float] = {}
        for col in METRIC_COLUMNS:
            vals = [
                float(v) for v in (getattr(r.metrics, col) for r in ok) if v is not None
            ]
            if vals:
                m = sum(vals) / len(vals)
                means[col] = round(m, 6)
                if len(vals) >= 2:
                    var = sum((v - m) ** 2 for v in vals) / (len(vals) - 1)
                    stds[col] = round(var ** 0.5, 6)
        arm_stats.append(
            ArmStats(
                arm_name=arm,
                arm_role=runs[0].spec.arm_role if runs else "treatment",
                n_success=len(ok),
                n_failed=len(runs) - len(ok),
                metric_mean=means,
                metric_std=stds,
            )
        )
    return BatchResult(
        exp_id=exp_id,
        n_runs=len(results),
        n_success=sum(1 for r in results if r.status == "success"),
        n_failed=sum(1 for r in results if r.status != "success"),
        duration_sec=round(duration_sec, 1),
        arm_stats=arm_stats,
        results=results,
    )


def render_summary_md(batch: BatchResult, dsl: ExperimentDSL | None = None) -> str:
    """人可读实验摘要（含每臂均值表 + 失败清单）。"""
    lines = [f"# 实验结果摘要：{batch.exp_id}", ""]
    if dsl is not None:
        lines += [
            f"- 环境：`{dsl.env_id}`　算法：`{dsl.algorithm}`　主指标：`{dsl.primary_metric}`",
            f"- 臂数 {len(dsl.arms)}　种子数 {batch.n_runs // max(1, len(dsl.arms))}　"
            f"总运行 {batch.n_runs}（成功 {batch.n_success} / 失败 {batch.n_failed}）",
            f"- 总耗时 {batch.duration_sec:.0f} 秒",
            "",
        ]
    else:
        lines += [f"- 总运行 {batch.n_runs}（成功 {batch.n_success} / 失败 {batch.n_failed}）；"
                  f"总耗时 {batch.duration_sec:.0f} 秒", ""]
    cols = ["success_rate", "mean_return", "return_std", "episode_length_mean", "steps_to_threshold"]
    header = "| 实验臂 | 角色 | 成功/失败 | " + " | ".join(cols) + " |"
    lines += [header, "|---" * (3 + len(cols)) + "|"]
    for st in batch.arm_stats:
        cells = []
        for c in cols:
            m = st.metric_mean.get(c)
            s = st.metric_std.get(c)
            if m is None:
                cells.append("—")
            elif s is None:
                cells.append(f"{m:.3f}")
            else:
                cells.append(f"{m:.3f} ± {s:.3f}")
        lines.append(
            f"| {st.arm_name} | {st.arm_role} | {st.n_success}/{st.n_failed} | " + " | ".join(cells) + " |"
        )
    lines.append("")
    failed = [r for r in batch.results if r.status != "success"]
    if failed:
        lines += ["## 失败运行（供自修复闭环消费）", ""]
        for r in failed:
            lines.append(f"- `{r.spec.run_key}`: {r.error}")
        lines.append("")
    return "\n".join(lines)


class RLLabService:
    """批量执行 + 聚合 + 产物落盘（runs/<exp_id>/summary.*，progress.jsonl 追加）。"""

    def __init__(self, settings: Settings | None = None, *, out_root: str | Path | None = None) -> None:
        self.settings = settings or get_settings()
        self.out_root = Path(out_root or (Path(self.settings.robo_data_dir) / "runs"))

    async def run_dsl(
        self,
        dsl: ExperimentDSL,
        *,
        seeds_override: list[int] | None = None,
        timesteps_override: int | None = None,
        eval_episodes: int = 20,
        keep_model: bool = True,
        on_run_done: Callable[[RunResult], None] | None = None,
    ) -> BatchResult:
        """串行执行 run 矩阵（本地 CPU）。docker/并行调度留待 T17。"""
        specs = expand_dsl(
            dsl,
            seeds_override=seeds_override,
            timesteps_override=timesteps_override,
            eval_episodes=eval_episodes,
        )
        exp_dir = self.out_root / dsl.id
        exp_dir.mkdir(parents=True, exist_ok=True)
        progress_path = exp_dir / "progress.jsonl"
        started = time.time()
        results: list[RunResult] = []
        for spec in specs:
            # SB3 训练是同步 CPU 密集任务；放进线程执行，避免阻塞 FastAPI 事件循环
            # （否则审批后整个服务会“假死”：页面刷新、创建项目、SSE 全部无响应）
            result = await asyncio.to_thread(
                train_and_eval, spec, self.out_root, keep_model=keep_model
            )
            results.append(result)
            with progress_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "ts": time.time(), "run_key": spec.run_key, "status": result.status,
                    "mean_return": result.metrics.mean_return,
                    "success_rate": result.metrics.success_rate,
                    "wallclock_sec": round(result.wallclock_sec, 1),
                    "done": len(results), "total": len(specs),
                }, ensure_ascii=False) + "\n")
            if on_run_done is not None:
                on_run_done(result)
        batch = aggregate(dsl.id, results, time.time() - started)
        (exp_dir / "summary.json").write_text(
            batch.model_dump_json(indent=2), encoding="utf-8"
        )
        (exp_dir / "summary.md").write_text(render_summary_md(batch, dsl), encoding="utf-8")
        batch.summary_dir = str(exp_dir)
        return batch