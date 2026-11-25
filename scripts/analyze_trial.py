"""T19 试用数据汇总：SUS、价值/可信度、任务完成率、省时对比、问题分级。

用法：python scripts/analyze_trial.py evals/trial/*.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from statistics import mean


def sus_score(items: list[int]) -> float:
    if len(items) != 10:
        raise ValueError("SUS 需要 10 题")
    total = sum((v - 1) if i % 2 == 0 else (5 - v) for i, v in enumerate(items))
    return round(total * 2.5, 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out", default="evals/trial/summary.md")
    args = ap.parse_args()

    rows = []
    for name in args.files:
        p = Path(name)
        if p.name == "template.json":
            continue
        rows.append(json.loads(p.read_text(encoding="utf-8")))
    if not rows:
        print("没有有效问卷（template.json 不计入）")
        return 1

    sus = [sus_score(r["sus"]) for r in rows]
    value_keys = ["saves_time", "statistics_trust", "traceability", "honest_limitations",
                  "continue_using"]
    values = {k: mean(r["value"][k] for r in rows) for k in value_keys}
    task_ok = [
        sum(1 for t in r["tasks"].values() if t["completed"]) / len(r["tasks"]) for r in rows
    ]
    manual_hours = [r["manual_baseline_hours"] for r in rows if r.get("manual_baseline_hours")]
    system_min = [r["system_minutes"] for r in rows if r.get("system_minutes")]
    issues: dict[str, list[str]] = {"P0": [], "P1": [], "P2": []}
    for r in rows:
        for i in r.get("issues", []):
            issues.setdefault(i.get("severity", "P2"), []).append(
                f"{r['participant_id']}: {i.get('page', '')} — {i.get('desc', '')}"
            )

    lines = [
        "# 外部试用汇总（T19）",
        "",
        f"- 有效问卷：**{len(rows)}** 份（{', '.join(r['participant_id'] for r in rows)}）",
        f"- SUS：均值 **{mean(sus):.1f}**（明细：{', '.join(str(x) for x in sus)}）",
        f"- 任务完成率：均值 **{mean(task_ok):.0%}**",
        "- 价值/可信度（1–5）：" + "；".join(f"{k}={v:.2f}" for k, v in values.items()),
    ]
    if manual_hours and system_min:
        lines.append(
            f"- 省时对比：人工基线 {mean(manual_hours):.1f} h → 系统 "
            f"{mean(system_min):.0f} min（约 {mean(manual_hours) * 60 / mean(system_min):.1f}×）"
        )
    lines += ["", "## 问题分级", ""]
    for level in ("P0", "P1", "P2"):
        items = issues.get(level, [])
        lines.append(f"### {level}（{len(items)}）")
        lines += [f"- {x}" for x in items] or ["- 无"]
        lines.append("")
    lines += ["## 开放题摘要", ""]
    for r in rows:
        o = r.get("open", {})
        lines += [
            f"### {r['participant_id']}（{r.get('background', '')}）",
            f"- 最有用：{o.get('best', '')}",
            f"- 最困惑：{o.get('confusing', '')}",
            f"- 最想改进：{o.get('one_change', '')}",
            "",
        ]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"已生成 {out}（{len(rows)} 份）｜SUS={mean(sus):.1f}｜完成率={mean(task_ok):.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
