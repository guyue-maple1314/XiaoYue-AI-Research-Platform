"""T17 实证脚本：导航矩阵（模拟后端）2 规划器 × 2 障碍密度 × 5 episodes。

用法：python scripts/try_ros_lab.py [--backend simulated|ros2] [--out data/runs_ros]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from mcp_servers.ros_lab import NavSpec, RosLabService  # noqa: E402


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="simulated", choices=["simulated", "ros2"])
    ap.add_argument("--out", default="data/runs_ros")
    ap.add_argument("--episodes", type=int, default=10)
    args = ap.parse_args()

    spec = NavSpec(
        exp_id="EXP-nav-dwb-mppi",
        planners=["DWB", "MPPI"],
        obstacle_density=[0.0, 0.3],
        episodes=args.episodes,
        backend=args.backend,
    )
    service = RosLabService(args.out)
    t0 = time.time()
    try:
        batch = await service.run_matrix(spec)
    except RuntimeError as exc:
        print(f"✗ {exc}")
        return 2

    print(f"后端 {batch.backend} | {len(spec.planners)} 规划器 × "
          f"{len(spec.obstacle_density)} 密度 × {spec.episodes} episodes = {batch.n_runs} 例")
    print(f"成功 {batch.n_success}/{batch.n_runs}（{batch.n_success / batch.n_runs:.1%}），"
          f"耗时 {time.time() - t0:.1f}s | 产物 {batch.summary_dir}")
    for cell, m in batch.metrics["cells"].items():
        print(f"  {cell}: 成功率 {m['success_rate']:.1%}  路径长 {m['mean_path_length']}  "
              f"碰撞 {m['mean_collisions']}  用时 {m['mean_duration_sec']}s")
    figure = batch.metrics.get("figure", "")
    print(f"图：{figure}" if figure else "图：未生成")
    if batch.backend == "simulated":
        print("注：模拟后端用于代码路径验证与演示兜底；TR-17.1 真机矩阵需 Linux + Gazebo。")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
