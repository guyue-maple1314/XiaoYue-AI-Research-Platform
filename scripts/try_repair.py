"""T9 TR-9.1 真实实证：注入 3 类故障 → 分类 → LLM 补丁 → 重跑/升级（K≤3）。

用法：
    python scripts/try_repair.py
三类故障：① env_id 不存在（env 类）② learning_rate 非法字符串（参数类）
③ reward_variant=shaping 用在 CartPole（方案不可行 → 升级 PI，不调用 LLM）。
产物：data/runs/repairs/<run_key>.json 留痕。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from mcp_servers.rl_lab.schemas import RunSpec
from robo_scientist.config import get_settings
from robo_scientist.gateway import ModelGateway
from robo_scientist.repair import RepairLoop, RepairOutcome

BASE = dict(
    exp_id="TR91", arm_role="control", seed=0, algorithm="PPO",
    total_timesteps=400, eval_episodes=3,
)

CASES = [
    {
        "name": "env-not-found",
        "expect": "recovered",
        "spec": RunSpec(arm_name="case-env", env_id="CartPole-v99",
                        parameters={"n_steps": 128, "batch_size": 64}, **BASE),
    },
    {
        "name": "bad-parameter",
        "expect": "recovered",
        "spec": RunSpec(arm_name="case-param", env_id="CartPole-v1",
                        parameters={"n_steps": 128, "batch_size": 64, "learning_rate": "abc"}, **BASE),
    },
    {
        "name": "plan-infeasible",
        "expect": "escalated",
        "spec": RunSpec(arm_name="case-plan", env_id="CartPole-v1", reward_variant="shaping",
                        parameters={"n_steps": 128, "batch_size": 64}, **BASE),
    },
]


def _print_outcome(name: str, outcome: RepairOutcome) -> None:
    print(f"\n--- {name}: {outcome.status} | 修复轮数 {outcome.rounds} | 首轮分类 {outcome.error_class} ---")
    for att in outcome.attempts:
        line = f"  round{att['round']}: {att['status']} | class={att.get('class', '—')} | action={att.get('action')}"
        if att.get("reason"):
            line += f" | {att['reason']}"
        if att.get("diff"):
            line += f" | diff={att['diff']}"
        print(line)
    print(f"  留痕：{outcome.log_path}")


async def main() -> None:
    settings = get_settings()
    gateway = ModelGateway(settings)
    out_root = Path(settings.robo_data_dir) / "runs"
    loop = RepairLoop(gateway, out_root)
    results: list[bool] = []
    try:
        for case in CASES:
            outcome = await loop.run(case["spec"])
            _print_outcome(case["name"], outcome)
            results.append(outcome.status == case["expect"])
    finally:
        await gateway.aclose()
    n_pass = sum(results)
    print(f"\nTR-9.1 汇总：{n_pass}/{len(CASES)} 类故障处置符合预期"
          f"（env/参数类在 K≤3 轮内恢复；方案类升级 PI）")
    sys.exit(0 if n_pass == len(CASES) else 1)


if __name__ == "__main__":
    asyncio.run(main())