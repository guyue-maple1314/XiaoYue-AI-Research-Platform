"""T7 TR-7.1 真实端到端验证：研究问题 → 候选假设 → PI 排序 → 实验 DSL → 静态预检闭环。

用法：
    python scripts/try_planner.py

3 个样例问题均基于 T6 真实精读产物（data/deep_reads/）中的证据；
另对每份 DSL 注入"仅 1 个种子"缺陷，验证被静态预检拦截。
产物：data/plans/<slug>_hypotheses.json、data/plans/<slug>_design.json。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robo_scientist.config import get_settings
from robo_scientist.gateway import ModelGateway
from robo_scientist.planner import (
    generate_hypotheses,
    generate_valid_design,
    render_design,
    validate_dsl,
)
from robo_scientist.reader import DeepReadResult, findings_to_evidences

QUESTIONS = [
    {
        "slug": "q1-ppo-clip-eps",
        "question": "在经典 Gymnasium 控制任务（CartPole-v1）上，PPO 的裁剪超参 clip_eps "
                    "是否存在最优区间？取 0.1/0.2/0.3 三个水平，比较最终平均回合回报与训练稳定性。",
        "sources": ["ppo"],
    },
    {
        "slug": "q2-ppo-no-clip",
        "question": "在 LunarLander-v2 上，去掉裁剪且不加 KL 惩罚的 PPO 变体是否会因破坏性策略更新"
                    "导致训练崩溃（平均回报显著更低或方差显著更大）？",
        "sources": ["ppo"],
    },
    {
        "slug": "q3-dqn-replay-size",
        "question": "在 CartPole-v1 上用 DQN 时，经验回放库容量（1万 vs 100万）是否显著影响学习稳定性"
                    "与最终平均回报？小回放库是否因相关性导致性能下降？",
        "sources": ["dqn"],
    },
]


def load_evidences(data_dir: Path, sources: list[str]):
    evidences = []
    for stem in sources:
        path = data_dir / "deep_reads" / f"{stem}_deepread.json"
        result = DeepReadResult.model_validate_json(path.read_text(encoding="utf-8"))
        evidences.extend(findings_to_evidences(result))
    return evidences


async def run_one(gateway: ModelGateway, q: dict, data_dir: Path) -> bool:
    slug = q["slug"]
    evidences = load_evidences(data_dir, q["sources"])
    print(f"\n{'='*80}\n{slug}\n问题：{q['question']}\n证据：{len(evidences)} 条")

    hypotheses, dropped = await generate_hypotheses(gateway, q["question"], evidences)
    print(f"候选假设 {len(hypotheses)} 条（丢弃 {len(dropped)}），按 PI 优先级排序：")
    for h in hypotheses:
        print(f"  [{h.priority:>2}] {h.id}: {h.statement[:100]}")
        print(f"        H0={h.null_hypothesis[:80]} | IV={h.independent_variables} | 证据={h.evidence_ids}")
    for d in dropped:
        print(f"  DROPPED: {d}")
    if not hypotheses:
        print("无可通过预检的假设！")
        return False

    chosen = hypotheses[0]
    dsl, hyp_used, violations, rounds = await generate_valid_design(gateway, chosen, evidences)
    if hyp_used.independent_variables != chosen.independent_variables:
        moved = [v for v in chosen.independent_variables if v not in hyp_used.independent_variables]
        print(f"自变量和解：{moved} 全臂恒定 → 移入控制变量（IV={hyp_used.independent_variables}）")
    errors = [v for v in violations if v.severity == "error"]
    warnings = [v for v in violations if v.severity == "warning"]
    print(f"\n方案 {dsl.id}（生成轮数 {rounds}）：{dsl.algorithm} @ {dsl.env_id}，"
          f"{len(dsl.arms)} 臂 × {len(dsl.seeds)} 种子，d={dsl.power.min_effect_size} "
          f"建议 n≥{dsl.power.suggested_repeats}")
    for v in errors:
        print(f"  ERROR [{v.code}] {v.message}")
    for v in warnings:
        print(f"  warn  [{v.code}] {v.message}")
    print(f"静态预检：{'PASS' if not errors else 'FAIL'}（{len(errors)} error / {len(warnings)} warning）")

    out_dir = data_dir / "plans"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{slug}_hypotheses.json").write_text(
        json.dumps([h.model_dump() for h in hypotheses], ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / f"{slug}_design.json").write_text(dsl.model_dump_json(indent=2), encoding="utf-8")
    (out_dir / f"{slug}_design.md").write_text(render_design(dsl), encoding="utf-8")

    # —— 缺陷注入：仅 1 个种子，必须被功效预检拦截 ——
    broken = dsl.model_copy(update={"seeds": [0], "n_repeats": 1})
    bad_codes = {v.code for v in validate_dsl(broken, hypothesis=hyp_used) if v.severity == "error"}
    blocked = "D016" in bad_codes
    print(f"缺陷注入（seeds=[0]）：{'被拦截 D016' if blocked else '未拦截！'}")
    return not errors and blocked


async def main() -> None:
    settings = get_settings()
    data_dir = settings.robo_data_dir
    gateway = ModelGateway(settings)
    try:
        results = []
        for q in QUESTIONS:
            results.append(await run_one(gateway, q, data_dir))
    finally:
        await gateway.aclose()
    n_pass = sum(results)
    print(f"\n{'='*80}\nTR-7.1 汇总：{n_pass}/{len(QUESTIONS)} 个样例生成合法 DSL 且缺陷方案均被拦截")
    sys.exit(0 if n_pass == len(QUESTIONS) else 1)


if __name__ == "__main__":
    asyncio.run(main())
