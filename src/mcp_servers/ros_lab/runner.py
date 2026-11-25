"""导航矩阵执行器（T17）：展开（规划器 × 障碍密度 × episodes）→ 逐 episode 执行 → 统一产物。"""

from __future__ import annotations

import asyncio
import csv
import json
import time
from pathlib import Path
from typing import Any

from mcp_servers.ros_lab.backend import NavBackend, get_backend
from mcp_servers.ros_lab.schemas import NavBatch, NavEpisodeResult, NavSpec
from robo_scientist.stats.plots import grouped_bar_with_ci


def expand_spec(spec: NavSpec) -> list[tuple[str, float, int]]:
    return [
        (planner, float(density), ep)
        for planner in spec.planners
        for density in spec.obstacle_density
        for ep in range(spec.episodes)
    ]


def render_summary_md(batch: NavBatch) -> str:
    by_cell: dict[str, list[NavEpisodeResult]] = {}
    for r in batch.results:
        by_cell.setdefault(f"{r.planner} @ 密度 {r.obstacle_density:.1f}", []).append(r)
    lines = [
        f"# 导航矩阵摘要：{batch.exp_id}",
        "",
        f"- 后端：`{batch.backend}`　world：`{batch.metrics.get('world', '')}`",
        f"- 总 episode：{batch.n_runs}（成功 {batch.n_success}，成功率 "
        f"{batch.n_success / max(1, batch.n_runs):.1%}）",
        f"- 总耗时：{batch.duration_sec:.1f}s",
        "",
        "| 规划器 @ 障碍密度 | 成功/总数 | 成功率 | 平均路径长 | 平均碰撞 | 平均用时(s) |",
        "|---|---|---|---|---|---|",
    ]
    for cell, rs in by_cell.items():
        n = len(rs)
        ok = sum(1 for r in rs if r.success)
        lines.append(
            f"| {cell} | {ok}/{n} | {ok / n:.1%} | "
            f"{sum(r.path_length for r in rs) / n:.2f} | "
            f"{sum(r.collisions for r in rs) / n:.2f} | "
            f"{sum(r.duration_sec for r in rs) / n:.1f} |"
        )
    return "\n".join(lines)


class NavRunner:
    """导航矩阵执行器：后端可替换（simulated / ros2）。"""

    def __init__(
        self,
        *,
        out_root: str | Path | None = None,
        backend: NavBackend | None = None,
        backend_name: str = "simulated",
    ) -> None:
        self.out_root = Path(out_root or "data/runs_ros")
        self.backend = backend or get_backend(backend_name)

    async def run(
        self,
        spec: NavSpec,
        *,
        on_episode_done: Any = None,
    ) -> NavBatch:
        started = time.time()
        out_dir = self.out_root / spec.exp_id
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "spec.json").write_text(
            spec.model_dump_json(indent=2), encoding="utf-8"
        )
        cases = expand_spec(spec)
        results: list[NavEpisodeResult] = []
        rows: list[list[Any]] = []

        for planner, density, ep in cases:
            ep_dir = out_dir / f"{planner}_d{density:.2f}_e{ep}"
            result = await asyncio.to_thread(
                self.backend.run_episode, spec, planner, density, ep, ep_dir
            )
            results.append(result)
            rows.append([
                planner, density, ep, int(result.success), result.path_length,
                result.collisions, result.duration_sec,
            ])
            if callable(on_episode_done):
                on_episode_done(result)

        with (out_dir / "episodes.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                ["planner", "obstacle_density", "episode", "success", "path_length",
                 "collisions", "duration_sec"]
            )
            writer.writerows(rows)

        # 聚合指标：每个（规划器 × 密度）单元的成功率/路径长
        cells: dict[str, list[NavEpisodeResult]] = {}
        for r in results:
            cells.setdefault(f"{r.planner}@d{r.obstacle_density:.1f}", []).append(r)
        metrics: dict[str, Any] = {"world": spec.world, "cells": {}}
        for key, rs in cells.items():
            n = len(rs)
            metrics["cells"][key] = {
                "n": n,
                "success_rate": sum(1 for r in rs if r.success) / n,
                "mean_path_length": round(sum(r.path_length for r in rs) / n, 3),
                "mean_collisions": round(sum(r.collisions for r in rs) / n, 3),
                "mean_duration_sec": round(sum(r.duration_sec for r in rs) / n, 3),
            }
        try:
            grouped_bar_with_ci(
                [
                    {"name": key.replace("@", "\n"), "role": "control",
                     "mean": v["success_rate"], "std": 0.0}
                    for key, v in metrics["cells"].items()
                ],
                "success_rate", out_dir / "figure.png",
                title=f"{spec.exp_id} success rate", y_label="success rate",
            )
            figure = str(out_dir / "figure.png")
        except Exception:  # noqa: BLE001 - 图表失败不影响指标
            figure = ""

        batch = NavBatch(
            exp_id=spec.exp_id,
            backend=self.backend.name,
            n_runs=len(results),
            n_success=sum(1 for r in results if r.success),
            duration_sec=round(time.time() - started, 1),
            results=results,
            summary_dir=str(out_dir),
            metrics=metrics,
        )
        (out_dir / "summary.json").write_text(
            json.dumps(batch.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (out_dir / "summary.md").write_text(render_summary_md(batch), encoding="utf-8")
        batch.metrics["figure"] = figure
        return batch
