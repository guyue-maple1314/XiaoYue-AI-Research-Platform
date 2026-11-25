"""T10 TR-10.2 真实端到端：研究问题在七角色编排下完整跑通。

问题 → 检索员检索 → 精读员抽证据 → 假设生成器(+PI 裁决) → 实验工程师(方案+A2A/本地执行)
→ 统计师 → 审稿人 → PI 报告。
用法：
    python scripts/try_agents_e2e.py [--limit 3] [--timesteps 1200] [--seeds 0,1] \
        [--max-papers 1] [--a2a http://127.0.0.1:9990]
事件 trace 全量落盘 data/agent_runs/{thread_id}.jsonl（供 TR-10.3 协作评审）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from robo_scientist.agents import ALL_ROLES
from robo_scientist.config import get_settings
from robo_scientist.gateway import ModelGateway
from robo_scientist.orchestrator import EventBus, RealNodes, ResearchRunner

QUESTIONS = [
    {
        "title": "PPO 裁剪系数敏感性",
        "question": "在 CartPole-v1 上，PPO 的裁剪系数 clip_eps 是否存在最优区间？"
                    "请通过控制实验比较 0.1 / 0.2 / 0.3 三个水平的最终平均回报与稳定性。",
    },
    {
        "title": "DQN 回放库容量效应",
        "question": "在 CartPole-v1 上用 DQN 时，经验回放库容量（1 万 vs 100 万）是否显著影响"
                    "最终平均回报与训练稳定性？小回放库是否因样本相关性导致性能下降？",
    },
    {
        "title": "PPO 学习率敏感性",
        "question": "在 CartPole-v1 上，PPO 学习率（1e-4 / 3e-4 / 1e-3）对最终平均回报与"
                    "跨种子稳定性有何影响？请给出统计判定。",
    },
]


async def run_one(
    runner: ResearchRunner, bus: EventBus, q: dict, trace_dir: Path,
    data_dir: Path, repo_root: Path,
) -> dict:
    start_idx = len(bus.history)
    t0 = time.time()
    error = ""
    tb_text = ""
    snapshot: dict = {}
    try:
        tid, snapshot = await runner.start(
            q["question"], title=q["title"], thread_id=f"e2e-{int(t0)}-{abs(hash(q['title'])) % 1000}"
        )
    except Exception as exc:  # noqa: BLE001 - 记录失败现场（trace 仍有评审价值）
        error = f"{type(exc).__name__}: {exc}"
        tb_text = traceback.format_exc()
        tid = f"e2e-failed-{int(t0)}"
        snapshot = {}
    events = bus.history[start_idx:]
    trace_dir.mkdir(parents=True, exist_ok=True)
    trace_path = trace_dir / f"{tid}.jsonl"
    with trace_path.open("w", encoding="utf-8") as fh:
        for e in events:
            fh.write(json.dumps(e.model_dump(), ensure_ascii=False) + "\n")
    if tb_text:
        (trace_dir / f"{tid}.traceback.txt").write_text(tb_text, encoding="utf-8")
    if snapshot.get("state"):
        (trace_dir / f"{tid}.state.json").write_text(
            json.dumps(snapshot["state"], ensure_ascii=False, indent=2), encoding="utf-8"
        )

    state = snapshot.get("state", {})

    # T13：引用审计 + 复现包导出（失败不掩盖主流程结论）
    citation: dict = {}
    bundle_dir = ""
    if state.get("report") and (state.get("plan") or {}).get("dsl_json"):
        try:
            from robo_scientist.reporting import audit_report_text, export_repro_bundle

            md = state["report"].get("markdown", "")
            ev_ids = [e["id"] for e in state.get("evidences", [])]
            citation = audit_report_text(md, ev_ids)
            figures = [
                {"path": p, "caption": Path(p).stem}
                for p in state["report"].get("artifact_paths", [])
                if p.endswith(".png") and Path(p).parent.name == "figures"
            ]
            info = export_repro_bundle(
                state,
                out_root=data_dir / "exports",
                repo_root=repo_root,
                name=f"{tid}-bundle",
                runs_root=data_dir / "runs",
                figures=figures,
            )
            bundle_dir = info["bundle_dir"]
        except Exception as exc:  # noqa: BLE001
            bundle_dir = f"export-failed: {type(exc).__name__}: {exc}"

    roles_spoke = sorted({
        e.data.get("role", "") for e in events
        if e.type == "agent_message" and e.data.get("state") == "done"
    })
    summary = {
        "thread_id": tid,
        "title": q["title"],
        "phase": snapshot.get("phase", "failed"),
        "error": error,
        "elapsed_sec": round(time.time() - t0, 1),
        "n_events": len(events),
        "roles_active": roles_spoke,
        "n_papers": len(state.get("papers", [])),
        "n_evidences": len(state.get("evidences", [])),
        "n_runs": len(state.get("runs", [])),
        "analysis_supported": (
            state.get("analyses", [{}])[-1].get("supported") if state.get("analyses") else None
        ),
        "review_decision": (
            state.get("reviews", [{}])[-1].get("decision") if state.get("reviews") else None
        ),
        "report_chars": len((state.get("report") or {}).get("markdown", "")),
        "citation_coverage": citation.get("coverage"),
        "citation_passed": citation.get("passed"),
        "citation_conclusion_lines": citation.get("n_conclusion_lines"),
        "bundle_dir": bundle_dir,
        "trace": str(trace_path),
    }
    return summary


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=len(QUESTIONS))
    ap.add_argument("--only", type=int, default=0, help="仅跑第 N 题（1-based；0=按 limit）")
    ap.add_argument("--timesteps", type=int, default=1200, help="演示覆盖步数（执行期降本）")
    ap.add_argument("--seeds", default="0,1", help="演示覆盖种子（执行期降本）")
    ap.add_argument("--max-papers", type=int, default=1, help="精读论文数上限")
    ap.add_argument("--a2a", default="", help="A2A 实验服务端点（空=本地直连）")
    args = ap.parse_args()

    settings = get_settings()
    settings.ensure_dirs()
    gateway = ModelGateway(settings)
    bus = EventBus()
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    real = RealNodes(
        bus, gateway,
        auto_approve=True,
        a2a_endpoint=args.a2a,
        max_papers=args.max_papers,
        demo_timesteps=args.timesteps,
        demo_seeds=seeds,
    )
    runner = await ResearchRunner.create(
        settings, auto_approve=True, nodes=real.as_dict(), bus=bus,
        db_path=settings.robo_data_dir / "db" / "agents_e2e.sqlite3",
    )
    repo_root = Path(__file__).resolve().parent.parent
    print(f"七角色：{len(ALL_ROLES)} 个 | 执行模式：{'A2A ' + args.a2a if args.a2a else '本地直连'} | "
          f"演示步数 {args.timesteps} | 种子 {seeds}")
    summaries = []
    selected = QUESTIONS[: args.limit]
    if args.only:
        selected = [QUESTIONS[args.only - 1]]
    try:
        for q in selected:
            print(f"\n{'='*80}\n[{q['title']}] 开始：{q['question'][:80]}...")
            s = await run_one(
                runner, bus, q, settings.robo_data_dir / "agent_runs",
                settings.robo_data_dir, repo_root,
            )
            summaries.append(s)
            status = "✓" if not s["error"] and s["phase"] == "completed" else "✗"
            cov = s["citation_coverage"]
            cov_text = f"{cov:.0%}" if isinstance(cov, (int, float)) else "n/a"
            print(f"{status} phase={s['phase']} 耗时 {s['elapsed_sec']}s | "
                  f"论文 {s['n_papers']} | 证据 {s['n_evidences']} | runs {s['n_runs']} | "
                  f"统计支持={s['analysis_supported']} | 审稿={s['review_decision']} | "
                  f"报告 {s['report_chars']} 字 | 引用覆盖率 {cov_text}")
            print(f"  活跃角色：{', '.join(s['roles_active']) or '无'}")
            if s["bundle_dir"]:
                print(f"  复现包：{s['bundle_dir']}")
            if s["error"]:
                print(f"  错误：{s['error']}")
    finally:
        await runner.close()
        await gateway.aclose()

    (settings.robo_data_dir / "agent_runs" / "summary.json").write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    n_ok = sum(1 for s in summaries if not s["error"] and s["phase"] == "completed")
    print(f"\n{'='*80}\nTR-10.2 汇总：{n_ok}/{len(summaries)} 个问题端到端完成"
          f"（前置：七角色全部参与 = "
          f"{sum(1 for s in summaries if len(s['roles_active']) >= 5)}/{len(summaries)}）")
    sys.exit(0 if n_ok == len(summaries) else 1)


if __name__ == "__main__":
    asyncio.run(main())