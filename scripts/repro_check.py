"""T21 一键复现自检：环境、产物、固定种子指标偏差（≤10%）。

用法：
  python scripts/repro_check.py --env-only          # 只查环境与产物（秒级）
  python scripts/repro_check.py --dsl data/plans/q1-ppo-clip-eps_design.json
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

PACKAGES = {
    "numpy": "numpy",
    "pandas": "pandas",
    "matplotlib": "matplotlib",
    "scipy": "scipy",
    "gymnasium": "gymnasium",
    "minigrid": "minigrid",
    "stable_baselines3": "stable_baselines3",
    "torch": "torch",
    "langgraph": "langgraph",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "mcp": "mcp",
}


def check_env() -> list[tuple[str, bool, str]]:
    rows = [("Python", sys.version_info >= (3, 11), platform.python_version())]
    for label, mod in PACKAGES.items():
        ok = importlib.util.find_spec(mod) is not None
        version = ""
        if ok:
            try:
                version = getattr(__import__(mod), "__version__", "")
            except Exception:  # noqa: BLE001
                version = ""
        rows.append((label, ok, version))
    return rows


def check_artifacts() -> list[tuple[str, bool, str]]:
    data = ROOT / "data"
    items = [
        ("复现包目录", (data / "exports").is_dir(), ""),
        ("实验产物目录", (data / "runs").is_dir(), ""),
        ("问题库（8 题）", (ROOT / "evals" / "question_bank" / "questions_v1.yaml").exists(), ""),
        ("工作台前端", (ROOT / "frontend" / "index.html").exists(), ""),
        ("演示数据集", (ROOT / "docs" / "demo_report.md").exists(), ""),
    ]
    return items


async def determinism(dsl_path: Path, timesteps: int, seeds: list[int]) -> dict:
    from mcp_servers.rl_lab.service import RLLabService
    from robo_scientist.planner.schemas import ExperimentDSL

    dsl = ExperimentDSL.model_validate_json(dsl_path.read_text(encoding="utf-8"))
    service = RLLabService()
    batch = await service.run_dsl(
        dsl, seeds_override=seeds, timesteps_override=timesteps, eval_episodes=10,
        keep_model=False,
    )
    values: dict[str, list[float]] = {}
    for r in batch.results:
        if r.status != "success":
            continue
        values.setdefault(r.spec.arm_name, []).append(float(r.metrics.mean_return or 0.0))
    return {
        "exp_id": dsl.id,
        "n_success": batch.n_success,
        "n_runs": batch.n_runs,
        "means": {arm: round(sum(v) / len(v), 3) for arm, v in values.items()},
        "summary_dir": batch.summary_dir,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-only", action="store_true")
    ap.add_argument("--dsl", default="data/plans/q1-ppo-clip-eps_design.json")
    ap.add_argument("--timesteps", type=int, default=600)
    ap.add_argument("--seeds", default="0,1")
    ap.add_argument("--out", default="data/repro_check.json")
    args = ap.parse_args()

    ok = True
    print("== 环境 ==")
    for label, passed, extra in check_env():
        ok &= passed
        print(f"  [{'✓' if passed else '✗'}] {label} {extra}")
    print("== 产物 ==")
    for label, passed, extra in check_artifacts():
        ok &= passed
        print(f"  [{'✓' if passed else '✗'}] {label} {extra}")

    result: dict = {"env_ok": ok, "platform": platform.platform()}
    if not args.env_only:
        dsl = ROOT / args.dsl
        if not dsl.exists():
            print(f"✗ 找不到 DSL：{dsl}")
            return 2
        seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
        print(f"== 固定种子复现（{dsl.name}, {args.timesteps} 步, 种子 {seeds}）==")
        first = asyncio.run(determinism(dsl, args.timesteps, seeds))
        second = asyncio.run(determinism(dsl, args.timesteps, seeds))
        devs = {}
        for arm, v in first["means"].items():
            base = second["means"].get(arm, 0.0)
            dev = abs(v - base) / max(abs(base), 1e-6)
            devs[arm] = round(dev, 4)
        worst = max(devs.values()) if devs else 1.0
        print(f"  第一次：{first['means']}")
        print(f"  第二次：{second['means']}")
        print(f"  最大相对偏差：{worst:.2%}（阈值 10%）")
        result.update({
            "first": first, "second": second, "deviations": devs,
            "max_deviation": worst, "deviation_ok": worst <= 0.10,
        })
        ok &= worst <= 0.10 and first["n_success"] == first["n_runs"]

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    result["ok"] = ok
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结论：{'PASS' if ok else 'FAIL'}　报告：{args.out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
