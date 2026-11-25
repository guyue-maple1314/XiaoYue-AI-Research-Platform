"""T11 TR-11.2 统计严谨性盲评：独立模型评审 3 份技术报告（rubric 1-5，阈值 ≥4）。

评审模型（intern-s1-pro）≠ 执行链路模型（intern-s2），报告来源隐瞒。
量表锚点：1=结论无统计支撑；3=有假设检验但缺效应量/CI/校正；
5=检验+效应量+CI+多重比较校正+不确定性表述+局限如实呈现。
产物：data/agent_runs/rigor_review.md + rigor_review.json
用法：python scripts/eval_rigor.py [--limit 3]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robo_scientist.config import get_settings
from robo_scientist.figure_pipeline.extract import loads_lenient_json
from robo_scientist.gateway import ModelGateway
from robo_scientist.gateway.models import ModelRole

RUBRIC = """你是独立统计评审专家。请评审一份自主科研智能体产出的技术报告。
评估维度：统计方法适当性（非参/参数选择）、效应量报告、置信区间、多重比较处理、
不确定性与局限表述、结论与证据的一致性。量表锚点（1-5）：
1 = 结论无统计支撑；3 = 有假设检验但缺效应量/CI/校正；
5 = 检验+效应量+CI+多重比较校正+不确定性表述+局限如实呈现。
输出 JSON（严格只输出 JSON，第一个字符必须是 {；字符串值内禁止英文半角双引号，用「」）：
{"method_appropriate": 1-5, "effect_and_ci": 1-5, "uncertainty_honesty": 1-5, "consistency": 1-5,
 "score": 1-5, "evidence": "引用报告中的具体表述作为依据", "justification": "总评两句以内"}"""


def load_report_payload(state_path: Path) -> dict:
    state = json.loads(state_path.read_text(encoding="utf-8"))
    report = state.get("report") or {}
    analyses = state.get("analyses") or []
    a = analyses[-1] if analyses else {}
    rigor = None
    for t in a.get("statistical_tests", []):
        if t.get("name") == "rigor":
            rigor = {k: v for k, v in t.items() if k not in ("name", "pair")}
    return {
        "question": (state.get("meta") or {}).get("question", ""),
        "report_markdown": (report.get("markdown") or "")[:6000],
        "analysis_supported": a.get("supported"),
        "rigor": rigor,
    }


async def review_one(gateway: ModelGateway, state_path: Path) -> dict:
    payload = load_report_payload(state_path)
    prompt = (
        "以下是待评审材料的摘要（来源已隐瞒）：\n"
        f"{json.dumps(payload, ensure_ascii=False, indent=2)[:8000]}\n\n{RUBRIC}"
    )
    resp = await gateway.chat(
        [{"role": "user", "content": prompt}],
        role=ModelRole.SEARCH,
        temperature=0.1,
        max_tokens=1024,
        thinking=False,
        purpose="rigor-rubric",
    )
    start, end = resp.content.find("{"), resp.content.rfind("}")
    result = loads_lenient_json(resp.content[start : end + 1])
    result["source"] = state_path.name
    return result


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3)
    args = ap.parse_args()

    settings = get_settings()
    runs_dir = settings.robo_data_dir / "agent_runs"
    states = sorted(
        [p for p in runs_dir.glob("e2e-*.state.json") if "failed" not in p.name],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[: args.limit]
    if not states:
        print("未找到运行 state（先运行 scripts/try_agents_e2e.py）")
        sys.exit(1)

    gateway = ModelGateway(settings)
    results = []
    try:
        for s in states:
            r = await review_one(gateway, s)
            results.append(r)
            print(f"{s.name}: score={r.get('score')}/5 | method={r.get('method_appropriate')} "
                  f"effect_ci={r.get('effect_and_ci')} honesty={r.get('uncertainty_honesty')} "
                  f"consistency={r.get('consistency')}")
            print(f"  依据：{str(r.get('evidence', ''))[:160]}")
    finally:
        await gateway.aclose()

    scores = [int(r.get("score", 0)) for r in results]
    avg = sum(scores) / len(scores) if scores else 0
    md = ["# TR-11.2 统计严谨性盲评（评审模型 intern-s1-pro，执行模型 intern-s2）", "",
          f"评审报告数：{len(results)}；平均分：{avg:.2f}（阈值 ≥4）", "",
          "| 报告 | 总分 | 方法适当性 | 效应量/CI | 不确定性诚实度 | 一致性 | 依据 |",
          "|---|---|---|---|---|---|---|"]
    for r in results:
        md.append(f"| {r['source']} | {r.get('score')} | {r.get('method_appropriate')} | "
                  f"{r.get('effect_and_ci')} | {r.get('uncertainty_honesty')} | "
                  f"{r.get('consistency')} | {str(r.get('evidence', ''))[:120]} |")
    md += ["", "## 总评", ""] + [f"- {r['source']}: {r.get('justification', '')}" for r in results]
    (runs_dir / "rigor_review.md").write_text("\n".join(md), encoding="utf-8")
    (runs_dir / "rigor_review.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nTR-11.2 汇总：平均 {avg:.2f}/5（{len(results)} 份报告）；"
          f"产物 {runs_dir / 'rigor_review.md'}")
    sys.exit(0 if avg >= 4 else 1)


if __name__ == "__main__":
    asyncio.run(main())