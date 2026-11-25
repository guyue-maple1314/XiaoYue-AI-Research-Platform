"""T10 TR-10.3 协作合理性盲评：独立模型评审 3 份运行 trace（rubric 1-5，阈值 ≥4）。

评审模型（intern-s1-pro）≠ 执行链路模型（intern-s2），trace 来源隐瞒。
量表锚点：1=单轮套壳；3=角色齐但协作机械；5=分工明确、有辩论/裁决/重规划且缩短解决路径。
产物：data/agent_runs/collaboration_review.md + collaboration_review.json
用法：python scripts/eval_collaboration.py [--limit 3]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robo_scientist.config import get_settings
from robo_scientist.figure_pipeline.extract import loads_lenient_json
from robo_scientist.gateway import ModelGateway
from robo_scientist.gateway.models import ModelRole

RUBRIC = """你是多智能体系统独立评审专家。请评审一次"自主科研智能体"运行的事件 trace，
评估其协作合理性（角色边界清晰、无无效扯皮、PI 裁决有效、重规划有据）。量表锚点：
1 = 单轮套壳（角色名字不同但实为一次调用）；
3 = 角色齐全但协作机械（无辩论/无裁决/无重规划）；
5 = 分工明确，出现真实的辩论→裁决→重规划链且缩短了解决路径。
输出 JSON（严格只输出 JSON，第一个字符必须是 {；字符串值内禁止英文半角双引号，用「」）：
{"role_clarity": 1-5, "no_churn": 1-5, "pi_verdict_effective": 1-5, "score": 1-5,
 "evidence": "引用 trace 中的具体事件作为依据", "justification": "总评两句以内"}"""


def summarize_trace(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    events = [json.loads(ln) for ln in lines if ln.strip()]
    phases = [e["data"]["to"] for e in events if e["type"] == "phase_transition"]
    role_talk = Counter()
    samples: dict[str, list[str]] = {}
    tools = Counter()
    verdicts = []
    for e in events:
        d = e.get("data") or {}
        if e["type"] == "agent_message" and d.get("state") == "done":
            role = d.get("role", "?")
            role_talk[role] += 1
            samples.setdefault(role, []).append(e.get("message", "")[:160])
        if e["type"] in ("tool_call", "tool_result"):
            tools[d.get("tool", "?")] += 1
        if e["type"] == "agent_message" and "决定：" in e.get("message", ""):
            verdicts.append(e["message"][:120])
    return {
        "n_events": len(events),
        "phase_sequence": phases,
        "role_utterances": dict(role_talk),
        "representative_quotes": {r: v[:2] for r, v in samples.items()},
        "tool_activity": dict(tools),
        "review_verdicts": verdicts,
    }


async def review_one(gateway: ModelGateway, trace_path: Path) -> dict:
    summary = summarize_trace(trace_path)
    prompt = (
        "以下是某次运行的协作摘要（完整 trace 的压缩视图，来源已隐瞒）：\n"
        f"{json.dumps(summary, ensure_ascii=False, indent=2)[:6000]}\n\n{RUBRIC}"
    )
    resp = await gateway.chat(
        [{"role": "user", "content": prompt}],
        role=ModelRole.SEARCH,
        temperature=0.1,
        max_tokens=1024,
        thinking=False,
        purpose="collaboration-rubric",
    )
    start, end = resp.content.find("{"), resp.content.rfind("}")
    payload = loads_lenient_json(resp.content[start : end + 1])
    payload["trace"] = trace_path.name
    payload["n_events"] = summary["n_events"]
    return payload


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3)
    args = ap.parse_args()

    settings = get_settings()
    runs_dir = settings.robo_data_dir / "agent_runs"
    traces = sorted(
        [p for p in runs_dir.glob("e2e-*.jsonl") if "failed" not in p.name],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[: args.limit]
    if not traces:
        print("未找到运行 trace（先运行 scripts/try_agents_e2e.py）")
        sys.exit(1)

    gateway = ModelGateway(settings)
    results = []
    try:
        for t in traces:
            r = await review_one(gateway, t)
            results.append(r)
            print(f"{t.name}: score={r.get('score')}/5 | "
                  f"role_clarity={r.get('role_clarity')} no_churn={r.get('no_churn')} "
                  f"pi_verdict={r.get('pi_verdict_effective')}")
            print(f"  依据：{str(r.get('evidence', ''))[:150]}")
    finally:
        await gateway.aclose()

    scores = [int(r.get("score", 0)) for r in results]
    avg = sum(scores) / len(scores) if scores else 0
    md = ["# TR-10.3 协作合理性评审（评审模型 intern-s1-pro，执行模型 intern-s2）", "",
          f"评审 trace 数：{len(results)}；平均分：{avg:.2f}（阈值 ≥4）", "",
          "| trace | 总分 | 角色边界 | 无扯皮 | PI 裁决 | 依据 |", "|---|---|---|---|---|---|"]
    for r in results:
        md.append(f"| {r['trace']} | {r.get('score')} | {r.get('role_clarity')} | "
                  f"{r.get('no_churn')} | {r.get('pi_verdict_effective')} | "
                  f"{str(r.get('evidence', ''))[:120]} |")
    md += ["", "## 总评", ""] + [f"- {r['trace']}: {r.get('justification', '')}" for r in results]
    (runs_dir / "collaboration_review.md").write_text("\n".join(md), encoding="utf-8")
    (runs_dir / "collaboration_review.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nTR-10.3 汇总：平均 {avg:.2f}/5（{len(results)} 份 trace）；"
          f"产物 {runs_dir / 'collaboration_review.md'}")
    sys.exit(0 if avg >= 4 else 1)


if __name__ == "__main__":
    asyncio.run(main())