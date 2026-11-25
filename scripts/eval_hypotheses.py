"""T7 TR-7.2 假设质量 rubric 盲评：独立模型按 1-5 锚定量表打分（阈值 ≥4）。

协议：
- 评审模型（intern-s1-pro，与生成方 intern-s2 不同）只看假设文本，不知道来源与优先级；
- 每个样例混入 1 条手写的模糊对照假设（中性编号），检验量表区分度；
- 候选随机 shuffle 后按 A/B/... 编号送审；
- PASS：被选中假设（优先级最高者）总分 ≥4 且模糊对照 ≤2。

产物：data/plans/<slug>_rubric.json + data/plans/tr72_blind_review.md（3 份盲评表）。
用法：python scripts/eval_hypotheses.py
"""

from __future__ import annotations

import asyncio
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robo_scientist.config import get_settings
from robo_scientist.figure_pipeline.extract import loads_lenient_json
from robo_scientist.gateway import ModelGateway
from robo_scientist.gateway.models import ModelRole

QUESTIONS = {
    "q1-ppo-clip-eps": "在经典 Gymnasium 控制任务（CartPole-v1）上，PPO 的裁剪超参 clip_eps "
                       "是否存在最优区间？取 0.1/0.2/0.3 三个水平，比较最终平均回合回报与训练稳定性。",
    "q2-ppo-no-clip": "在 LunarLander-v2 上，去掉裁剪且不加 KL 惩罚的 PPO 变体是否会因破坏性策略更新"
                      "导致训练崩溃（平均回报显著更低或方差显著更大）？",
    "q3-dqn-replay-size": "在 CartPole-v1 上用 DQN 时，经验回放库容量（1万 vs 100万）是否显著影响学习稳定性"
                          "与最终平均回报？小回放库是否因相关性导致性能下降？",
}

# 模糊对照：不可证伪、无变量、无判据（应得 1-2 分，用于验证量表区分度）
VAGUE_CONTROLS = {
    "q1-ppo-clip-eps": "clip_eps 对 PPO 的性能有一定影响，合适的取值会让训练更好。",
    "q2-ppo-no-clip": "PPO 的裁剪机制比较重要，去掉以后训练效果可能会变差。",
    "q3-dqn-replay-size": "经验回放库的大小会影响 DQN 的学习，容量合适时效果更好。",
}

RUBRIC = """你是独立评审专家，对研究假设按 5 级锚定量表盲评：
1 = 模糊不可验证（无明确变量/判据）；
3 = 可验证但变量或判据不全；
5 = H1/H0 清晰、自变量/因变量/控制变量明确、可证伪判据严谨、有文献证据支撑。
对每个候选给出：falsifiability（可证伪性评语）、variables（变量清晰度评语）、grounding（文献依据评语）、
justification（总评一句）、score（总分，整数 1-5）。
严格只输出 JSON，第一个字符必须是 {。JSON 字符串值内严禁出现英文半角双引号，引用/强调一律用中文「」。
{"scores": [{"label": "A", "score": 4, "falsifiability": "...", "variables": "...",
             "grounding": "...", "justification": "..."}, ...]}"""


def _render_candidate(h: dict) -> str:
    return (
        f"H1: {h.get('statement', '')}\n"
        f"H0: {h.get('null_hypothesis', '')}\n"
        f"自变量: {h.get('independent_variables', [])} | 因变量: {h.get('dependent_variables', [])} | "
        f"控制变量: {h.get('controlled_variables', [])}\n"
        f"预期效应: {h.get('expected_effect', '')}\n"
        f"可证伪判据: {h.get('falsification_criteria', '')}\n"
        f"支撑证据 id: {h.get('evidence_ids', [])}"
    )


async def eval_one(gateway: ModelGateway, slug: str, data_dir: Path) -> dict:
    hypotheses = json.loads(
        (data_dir / "plans" / f"{slug}_hypotheses.json").read_text(encoding="utf-8"))
    chosen_statement = hypotheses[0]["statement"]  # 优先级最高者（生成时已按 priority 降序）

    candidates = [(f"H{i+1}", _render_candidate(h)) for i, h in enumerate(hypotheses)]
    candidates.append(("W", f"H1: {VAGUE_CONTROLS[slug]}\n（无 H0/变量/判据声明）"))
    rng = random.Random(42)
    rng.shuffle(candidates)
    labels = {}
    blocks = []
    for i, (tag, text) in enumerate(candidates):
        label = chr(ord("A") + i)
        labels[label] = tag
        blocks.append(f"[{label}]\n{text}")
    prompt = (
        f"研究问题：{QUESTIONS[slug]}\n\n"
        f"候选假设（随机编号，来源已隐瞒）：\n\n" + "\n\n".join(blocks) + f"\n\n{RUBRIC}"
    )
    resp = await gateway.chat(
        [{"role": "user", "content": prompt}],
        role=ModelRole.SEARCH, temperature=0.1, max_tokens=4096, thinking=False,
        purpose="hypothesis-rubric-blind",
    )
    start, end = resp.content.find("{"), resp.content.rfind("}")
    payload = loads_lenient_json(resp.content[start:end + 1])
    scores = payload.get("scores", [])
    table = []
    for s in scores:
        tag = labels.get(s["label"], "?")
        table.append({
            "label": s["label"], "tag": tag, "score": int(s["score"]),
            "falsifiability": s.get("falsifiability", ""),
            "variables": s.get("variables", ""),
            "grounding": s.get("grounding", ""),
            "justification": s.get("justification", ""),
        })
    chosen = next((t for t in table if t["tag"] == "H1"), None)
    control = next((t for t in table if t["tag"] == "W"), None)
    ok = chosen is not None and control is not None and chosen["score"] >= 4 and control["score"] <= 2
    result = {"slug": slug, "question": QUESTIONS[slug], "chosen": chosen_statement,
              "chosen_score": chosen["score"] if chosen else None,
              "control_score": control["score"] if control else None,
              "pass": ok, "table": table}
    (data_dir / "plans" / f"{slug}_rubric.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def render_md(results: list[dict]) -> str:
    lines = ["# TR-7.2 假设质量盲评表（评审模型 intern-s1-pro，生成方 intern-s2，来源隐瞒）",
             "",
             "量表锚点：1=模糊不可验证；3=可验证但变量/判据不全；5=H1/H0 清晰、变量与判据严谨、有证据支撑。"
             "每样例混入 1 条手写模糊对照（W）。",
             ""]
    for r in results:
        lines += [f"## {r['slug']}（选中假设得分 {r['chosen_score']} / 对照 {r['control_score']}）",
                  "", f"研究问题：{r['question']}", "",
                  "| 编号 | 身份 | 总分 | 可证伪性 | 变量清晰度 | 文献依据 | 总评 |",
                  "|---|---|---|---|---|---|---|"]
        for t in sorted(r["table"], key=lambda x: x["label"]):
            identity = "被选中" if t["tag"] == "H1" else ("模糊对照" if t["tag"] == "W" else "候选")
            lines.append(
                f"| {t['label']} | {identity} | {t['score']} | {t['falsifiability']} | "
                f"{t['variables']} | {t['grounding']} | {t['justification']} |")
        lines.append("")
    return "\n".join(lines)


async def main() -> None:
    settings = get_settings()
    data_dir = settings.robo_data_dir
    gateway = ModelGateway(settings)
    results = []
    try:
        for slug in QUESTIONS:
            r = await eval_one(gateway, slug, data_dir)
            results.append(r)
            print(f"{r['slug']}: 选中假设 {r['chosen_score']}/5，模糊对照 {r['control_score']}/5 "
                  f"→ {'PASS' if r['pass'] else 'FAIL'}")
    finally:
        await gateway.aclose()
    md = render_md(results)
    (data_dir / "plans" / "tr72_blind_review.md").write_text(md, encoding="utf-8")
    n_pass = sum(r["pass"] for r in results)
    print(f"\nTR-7.2 汇总：{n_pass}/{len(results)} 个样例达标（阈值：选中 ≥4 且对照 ≤2）")
    sys.exit(0 if n_pass == len(results) else 1)


if __name__ == "__main__":
    asyncio.run(main())
