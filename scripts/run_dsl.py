"""T8 TR-8.1 实证：给定标准实验 DSL → 批量训练（臂 × 种子）→ 统一产物 + 聚合摘要。

用法：
    python scripts/run_dsl.py --dsl data/plans/q1-ppo-clip-eps_design.json --timesteps 6000
    python scripts/run_dsl.py --dsl data/plans/q1-ppo-clip-eps_design.json --seeds 0,1,2 --eval-episodes 10
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from mcp_servers.rl_lab.schemas import RunResult
from mcp_servers.rl_lab.service import RLLabService
from robo_scientist.planner.schemas import ExperimentDSL


async def main() -> None:
    ap = argparse.ArgumentParser(description="按实验 DSL 批量训练（TR-8.1）")
    ap.add_argument("--dsl", default="data/plans/q1-ppo-clip-eps_design.json")
    ap.add_argument("--timesteps", type=int, default=0, help="覆盖预算步数（演示降本）")
    ap.add_argument("--seeds", default="", help="覆盖种子列表，如 0,1,2")
    ap.add_argument("--eval-episodes", type=int, default=20)
    ap.add_argument("--no-model", action="store_true", help="不保存 model.zip")
    ap.add_argument("--out", default="", help="产物根目录（默认 data/runs）")
    args = ap.parse_args()

    dsl_path = Path(args.dsl)
    dsl = ExperimentDSL.model_validate_json(dsl_path.read_text(encoding="utf-8"))
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()] or None
    service = RLLabService(out_root=args.out or None)

    n_done = 0

    def on_done(r: RunResult) -> None:
        nonlocal n_done
        n_done += 1
        if r.status == "success":
            mr = r.metrics.mean_return
            sr = r.metrics.success_rate
            print(
                f"  [{n_done}] {r.spec.run_key} → success  "
                f"mean_return={mr:.1f}  success_rate={sr if sr is not None else '—'}  "
                f"({r.wallclock_sec:.0f}s)",
                flush=True,
            )
        else:
            print(f"  [{n_done}] {r.spec.run_key} → FAILED  {r.error}", flush=True)

    n_runs_est = len(dsl.arms) * len(seeds or dsl.seeds)
    print(f"DSL: {dsl.id} | {dsl.algorithm} @ {dsl.env_id} | "
          f"{len(dsl.arms)} 臂 × {len(seeds or dsl.seeds)} 种子 = {n_runs_est} runs | "
          f"步数 {args.timesteps or dsl.budget.total_timesteps}")
    t0 = time.time()
    batch = await service.run_dsl(
        dsl,
        seeds_override=seeds,
        timesteps_override=args.timesteps or None,
        eval_episodes=args.eval_episodes,
        keep_model=not args.no_model,
        on_run_done=on_done,
    )
    summary_md = (Path(batch.summary_dir) / "summary.md").read_text(encoding="utf-8")
    print("\n" + summary_md)
    print(f"总耗时 {time.time() - t0:.0f}s；成功 {batch.n_success}/{batch.n_runs}；"
          f"产物目录 {batch.summary_dir}")
    sys.exit(0 if batch.n_failed == 0 else 1)


if __name__ == "__main__":
    asyncio.run(main())