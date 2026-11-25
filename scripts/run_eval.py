"""T18 ResearchBench 评测与消融（可断点续跑）。

配置（4 组消融）：
- full        七角色全系统
- single_agent 去协作：所有节点以 PI 单一角色发言（同模型、同提示词体系）
- no_memory   去长记忆：runner 不挂记忆库（仅 checkpoint）
- no_review   去审稿回路：review 节点直接通过，不调用审稿人

指标：完成率、结论一致率（报告 vs 统计判定，确定性可重算）、引用覆盖率、
工具调用数/错误数、token、耗时、活跃角色数、失败 run 数。

用法：
  python scripts/run_eval.py --ids Q01,Q08 --configs full,single_agent,no_memory,no_review
  python scripts/run_eval.py --report-only
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sqlite3
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402

from robo_scientist.agents import AgentRuntime, RoleName  # noqa: E402
from robo_scientist.config import get_settings  # noqa: E402
from robo_scientist.gateway import ModelGateway  # noqa: E402
from robo_scientist.memory import ResearchMemory  # noqa: E402
from robo_scientist.orchestrator import EventBus, RealNodes, ResearchRunner  # noqa: E402
from robo_scientist.orchestrator.events import EventType  # noqa: E402
from robo_scientist.orchestrator.nodes import _log  # noqa: E402
from robo_scientist.orchestrator.state import ReviewVerdict  # noqa: E402
from robo_scientist.reporting import audit_report_text  # noqa: E402

CONFIGS = ["full", "single_agent", "no_memory", "no_review"]
OUT_DIR = ROOT / "evals" / "report"
RESULTS = OUT_DIR / "results.jsonl"


class SingleRoleRuntime(AgentRuntime):
    """消融：所有角色以 PI 发言（去除角色分工与协作）。"""

    async def speak(self, role: str, user_prompt: str, **kwargs: Any) -> Any:  # noqa: ANN401
        return await super().speak(RoleName.PI, user_prompt, **kwargs)


async def _auto_review(state: dict[str, Any]) -> dict[str, Any]:
    """消融：关闭审稿回路（直接通过，不调用审稿人）。"""
    return {
        "phase": "review",
        "reviews": [ReviewVerdict(
            round=int(state.get("revision_count", 0)) + 1,
            decision="approve",
            comments="消融配置：审稿回路已关闭",
        )],
        **_log("review", "auto-approve", {"ablation": "no_review"}),
    }


def _ledger_max_id(settings: Any) -> int:  # noqa: ANN401
    path = Path(settings.robo_data_dir) / "db" / "gateway.sqlite3"
    if not path.exists():
        return 0
    con = sqlite3.connect(str(path))
    try:
        row = con.execute("SELECT COALESCE(MAX(id), 0) FROM call_ledger").fetchone()
        return int(row[0])
    finally:
        con.close()


def _tokens_since(settings: Any, max_id: int) -> dict[str, int]:  # noqa: ANN401
    path = Path(settings.robo_data_dir) / "db" / "gateway.sqlite3"
    if not path.exists():
        return {"calls": 0, "tokens": 0, "cached": 0}
    con = sqlite3.connect(str(path))
    try:
        row = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(total_tokens),0), COALESCE(SUM(cached),0)"
            " FROM call_ledger WHERE id > ?", (max_id,),
        ).fetchone()
        return {"calls": int(row[0]), "tokens": int(row[1]), "cached": int(row[2])}
    finally:
        con.close()


NEG_PATTERNS = (
    "未支持", "不支持", "未获支持", "未获统计支持", "未能支持", "不足以支持",
    "缺乏统计依据", "不显著", "拒绝", "推翻",
)


def _conclusion_consistency(supported: bool | None, md: str) -> float:
    """确定性判定：报告结论是否与统计判定一致（可被日志重算）。"""
    if not md or supported is None:
        return 0.0
    neg = any(k in md for k in NEG_PATTERNS)
    if supported:
        return 1.0 if ("支持" in md and not neg) else 0.0
    return 1.0 if neg else 0.0


async def _run_case(
    q: dict[str, Any], cfg: str, *, settings: Any, bus: EventBus, memory: ResearchMemory,
    timesteps: int, seeds: list[int],
) -> dict[str, Any]:
    tid = f"eval-{q['id']}-{cfg}-{int(time.time())}"
    start_idx = len(bus.history)
    ledger_id = _ledger_max_id(settings)
    t0 = time.time()
    error = ""
    state: dict[str, Any] = {}
    phase = "failed"
    runner = None
    gateway = None
    try:
        gateway = ModelGateway(settings)
        real = RealNodes(
            bus, gateway, auto_approve=True, max_papers=1,
            demo_timesteps=timesteps, demo_seeds=seeds,
        )
        if cfg == "single_agent":
            real.runtime = SingleRoleRuntime(gateway, bus)
        nodes = real.as_dict()
        if cfg == "no_review":
            nodes["review"] = _auto_review
        runner = await ResearchRunner.create(
            settings,
            auto_approve=True,
            bus=bus,
            nodes=nodes,
            db_path=Path(settings.robo_data_dir) / "db" / f"eval-{cfg}.sqlite3",
            memory=None if cfg == "no_memory" else memory,
        )
        _, snap = await runner.start(q["question"], title=q["title"], thread_id=tid)
        state, phase = snap.get("state", {}), snap.get("phase", "")
    except Exception as exc:  # noqa: BLE001 - 单例失败不阻断矩阵
        error = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    finally:
        if runner is not None:
            await runner.close()
        if gateway is not None:
            await gateway.aclose()

    events = bus.history[start_idx:]
    # 只统计真正发生模型调用的角色（runtime.speak 事件带 purpose；节点公告不带）
    roles = sorted({
        e.data.get("role", "") for e in events
        if e.type == EventType.AGENT_MESSAGE
        and e.data.get("state") == "done"
        and e.data.get("purpose")
    })
    runs = state.get("runs", [])
    analyses = state.get("analyses", [])
    a = analyses[-1] if analyses else {}
    md = (state.get("report") or {}).get("markdown", "")
    ev_ids = [e.get("id", "") for e in state.get("evidences", [])]
    audit = audit_report_text(md, ev_ids) if md else {"coverage": 0.0, "passed": False}
    tokens = _tokens_since(settings, ledger_id)
    return {
        "question_id": q["id"],
        "config": cfg,
        "thread_id": tid,
        "completed": phase == "completed" and not error,
        "phase": phase,
        "error": error,
        "supported": a.get("supported"),
        "conclusion_consistency": _conclusion_consistency(a.get("supported"), md),
        "citation_coverage": audit.get("coverage", 0.0),
        "citation_passed": audit.get("passed", False),
        "n_papers": len(state.get("papers", [])),
        "n_evidences": len(state.get("evidences", [])),
        "n_runs": len(runs),
        "n_runs_success": sum(1 for r in runs if r.get("status") == "success"),
        "n_roles_active": len(roles),
        "roles": roles,
        "tool_calls": sum(1 for e in events if e.type == EventType.TOOL_CALL),
        "tool_errors": sum(1 for e in events if e.type == EventType.ERROR),
        "hitl": sum(1 for e in events if e.type == EventType.APPROVAL_REQUEST),
        "report_chars": len(md),
        "review_decision": (state.get("reviews") or [{}])[-1].get("decision"),
        "tokens": tokens["tokens"],
        "model_calls": tokens["calls"],
        "cached_calls": tokens["cached"],
        "elapsed_sec": round(time.time() - t0, 1),
        "ts": time.time(),
    }


def _load_results() -> list[dict[str, Any]]:
    if not RESULTS.exists():
        return []
    rows = []
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="Q01,Q08")
    ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--timesteps", type=int, default=600)
    ap.add_argument("--seeds", default="0,1")
    ap.add_argument("--bank", default=str(ROOT / "evals" / "question_bank" / "questions_v1.yaml"))
    ap.add_argument("--force", action="store_true", help="重跑已完成组合")
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.report_only:
        write_report(_load_results())
        return 0

    bank = yaml.safe_load(Path(args.bank).read_text(encoding="utf-8"))
    by_id = {q["id"]: q for q in bank["questions"]}
    ids = [x.strip() for x in args.ids.split(",") if x.strip()]
    configs = [x.strip() for x in args.configs.split(",") if x.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    settings = get_settings()
    settings.ensure_dirs()
    memory = ResearchMemory(Path(settings.robo_data_dir) / "db" / "memory.sqlite3")
    bus = EventBus()

    done = {f"{r['question_id']}|{r['config']}" for r in _load_results()
            if r.get("completed") and not r.get("error")}
    cases = [(by_id[i], c) for i in ids if i in by_id for c in configs]
    print(f"矩阵：{len(cases)} 例（{len(ids)} 题 × {len(configs)} 配置），已完成 {len(done)} 例")
    try:
        for q, cfg in cases:
            key = f"{q['id']}|{cfg}"
            if key in done and not args.force:
                print(f"  跳过已完成 {key}")
                continue
            print(f"\n▶ {q['id']} / {cfg}：{q['title']}", flush=True)
            rec = await _run_case(
                q, cfg, settings=settings, bus=bus, memory=memory,
                timesteps=args.timesteps, seeds=seeds,
            )
            with RESULTS.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            flag = "✓" if rec["completed"] else "✗"
            print(f"  {flag} phase={rec['phase']} 结论一致={rec['conclusion_consistency']} "
                  f"引用={rec['citation_coverage']:.0%} runs={rec['n_runs_success']}/{rec['n_runs']} "
                  f"角色={rec['n_roles_active']} tokens={rec['tokens']} 耗时={rec['elapsed_sec']}s"
                  + (f" 错误={rec['error'][:120]}" if rec["error"] else ""), flush=True)
    finally:
        memory.close()

    write_report(_load_results())
    return 0


# ---------------------------------------------------------------- 报告


def write_report(results: list[dict[str, Any]]) -> None:
    if not results:
        print("无结果可汇总")
        return
    # 同一（题号, 配置）可能有多次尝试（如失败后修复重跑）：取最新一次聚合
    attempts: dict[tuple[str, str], int] = {}
    for r in results:
        attempts[(r["question_id"], r["config"])] = attempts.get(
            (r["question_id"], r["config"]), 0
        ) + 1
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in results:
        latest[(r["question_id"], r["config"])] = r
    stale_failures = [
        r for r in results
        if r.get("error") and latest[(r["question_id"], r["config"])] is not r
    ]
    results = list(latest.values())
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    keys = ["question_id", "config", "completed", "phase", "supported",
            "conclusion_consistency", "citation_coverage", "n_papers", "n_evidences",
            "n_runs", "n_runs_success", "n_roles_active", "tool_calls", "tool_errors",
            "hitl", "report_chars", "review_decision", "tokens", "model_calls",
            "cached_calls", "elapsed_sec", "error"]
    with (OUT_DIR / "summary.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            writer.writerow(r)

    rows = []
    for cfg in CONFIGS:
        subset = [r for r in results if r["config"] == cfg]
        if not subset:
            continue
        n = len(subset)
        rows.append({
            "config": cfg,
            "n": n,
            "completion": sum(1 for r in subset if r["completed"]) / n,
            "consistency": sum(r["conclusion_consistency"] for r in subset) / n,
            "citation": sum(r["citation_coverage"] for r in subset) / n,
            "roles": sum(r["n_roles_active"] for r in subset) / n,
            "runs_ok": sum(r["n_runs_success"] for r in subset) / max(
                1, sum(r["n_runs"] for r in subset)),
            "tokens": sum(r["tokens"] for r in subset) / n,
            "elapsed": sum(r["elapsed_sec"] for r in subset) / n,
        })

    charts = _charts(rows)
    lines = [
        "# ResearchBench-Embodied 评测与消融报告（T18）",
        "",
        f"生成时间：{time.strftime('%Y-%m-%d %H:%M')}　样本：{len(results)} 例"
        f"（{len({r['question_id'] for r in results})} 题 × {len({r['config'] for r in results})} 配置）",
        "",
        "## 指标定义（全部可由原始日志重算）",
        "- **完成率**：`phase == completed` 且无异常。",
        "- **结论一致率**：报告结论与统计判定一致（支持→正文含「支持」且无否定；未支持→正文含"
        "「未支持/不支持」类表述）。",
        "- **引用覆盖率**：关键结论句带可解析 evidence 引用的比例（`reporting.audit`）。",
        "- **工具调用/错误**：事件总线 `tool_call` 与 `error` 计数。",
        "- **token**：评测窗口内网关账本增量（`call_ledger.id > 起始 id`）。"
        "注意：相同提示词会命中网关缓存，后跑的配置 token 偏低，跨配置对比仅作参考（见缓存列）。",
        "- **HITL**：自动模式下为 0（人工审批次数在 `approval_request` 事件中统计）。",
        "",
        "## 消融对比",
        "",
        "| 配置 | 样本 | 完成率 | 结论一致率 | 引用覆盖率 | 平均活跃角色 | run 成功率 | 平均 token | 平均耗时(s) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['config']} | {r['n']} | {r['completion']:.0%} | {r['consistency']:.0%} | "
            f"{r['citation']:.0%} | {r['roles']:.1f} | {r['runs_ok']:.0%} | "
            f"{r['tokens']:.0f} | {r['elapsed']:.0f} |"
        )
    lines += ["", "## 逐题结果", "",
              "| 题号 | 配置 | 尝试 | 完成 | 统计判定 | 结论一致 | 引用 | runs | 角色 | token | 耗时(s) |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda x: (x["question_id"], x["config"])):
        n_att = attempts.get((r["question_id"], r["config"]), 1)
        lines.append(
            f"| {r['question_id']} | {r['config']} | {n_att} | {'✓' if r['completed'] else '✗'} | "
            f"{'支持' if r['supported'] else '未支持'} | {r['conclusion_consistency']:.0%} | "
            f"{r['citation_coverage']:.0%} | {r['n_runs_success']}/{r['n_runs']} | "
            f"{r['n_roles_active']} | {r['tokens']} | {r['elapsed_sec']} |"
        )
    if charts:
        lines += ["", "## 对比图表", *[f"![{Path(c).name}]({Path(c).name})" for c in charts]]
    errs = [r for r in results if r.get("error")]
    if errs:
        lines += ["", "## 失败案例（当前最新一次）",
                  *[f"- {r['question_id']}/{r['config']}：{r['error'][:200]}" for r in errs]]
    if stale_failures:
        lines += ["", "## 历史失败尝试（已被后续成功重跑取代，保留为鲁棒性证据）",
                  *[f"- {r['question_id']}/{r['config']}（{r['elapsed_sec']}s）：{r['error'][:160]}"
                    for r in stale_failures]]
    (OUT_DIR / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"报告已生成：{OUT_DIR / 'report.md'}（{len(results)} 例）")


def _charts(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:  # noqa: BLE001
        return []
    specs = [
        ("completion", "Completion rate", "{:.0%}", 1.0),
        ("consistency", "Conclusion consistency", "{:.0%}", 1.0),
        ("citation", "Citation coverage", "{:.0%}", 1.0),
        ("tokens", "Avg tokens per run", "{:.0f}", None),
    ]
    paths = []
    for key, title, fmt, ymax in specs:
        fig, ax = plt.subplots(figsize=(6.4, 3.6))
        names = [r["config"] for r in rows]
        vals = [r[key] for r in rows]
        bars = ax.bar(names, vals, color=["#4C72B0", "#DD8452", "#55A868", "#8172B3"][:len(names)])
        ax.set_title(title)
        ax.set_ylim(0, ymax if ymax else max(vals) * 1.25 or 1)
        for b, v in zip(bars, vals, strict=True):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height(), fmt.format(v),
                    ha="center", va="bottom", fontsize=9)
        fig.tight_layout()
        path = OUT_DIR / f"chart_{key}.png"
        fig.savefig(path, dpi=150)
        plt.close(fig)
        paths.append(str(path))
    return paths


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
