"""演示数据集种子：向记忆库写入一个「已完成」的研究项目（不调用任何模型）。

用途：工作台（T16）浏览器验收与答辩演示兜底——七个视图都有真实结构的只读数据。
用法：python scripts/seed_demo.py [--thread-id demo-clip-eps]
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from robo_scientist.memory import open_memory  # noqa: E402
from robo_scientist.stats.plots import learning_curves  # noqa: E402

EXP = "EXP-DEMO-clip"
ARMS = {"clip_eps_0.1": 0.1, "clip_eps_0.2": 0.2, "clip_eps_0.3": 0.3}
BASE = {"clip_eps_0.2": 420.0, "clip_eps_0.1": 455.0, "clip_eps_0.3": 360.0}
SEEDS = [0, 1]


def _make_runs(data_dir: Path) -> list[dict]:
    runs = []
    curves: dict[str, list[tuple[int, float]]] = {}
    for arm, eps in ARMS.items():
        per_seed = []
        for seed in SEEDS:
            run_dir = data_dir / "runs" / EXP / arm / f"seed{seed}"
            run_dir.mkdir(parents=True, exist_ok=True)
            points = []
            base = BASE[arm] + (seed - 0.5) * 18 + (eps - 0.2) * 30
            with (run_dir / "curves.csv").open("w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(["timesteps", "episode", "return", "length"])
                for i in range(1, 41):
                    ret = round(20 + (base - 20) * (1 - 0.94 ** i), 2)
                    writer.writerow([i * 250, i, ret, 200])
                    points.append((i * 250, ret))
            per_seed.append(points)
            (run_dir / "metrics.json").write_text(
                json.dumps({"mean_return": points[-1][1], "success_rate": 0.8, "episode_length_mean": 195.0},
                           ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            runs.append({
                "id": f"{EXP}/{arm}/seed{seed}",
                "spec_id": EXP,
                "seed": seed,
                "status": "success",
                "metrics": {"mean_return": points[-1][1], "success_rate": 0.8},
                "artifacts": [str(run_dir / "curves.csv"), str(run_dir / "metrics.json")],
                "hypothesis_id": "H1",
            })
        curves[arm] = [
            (int(sum(p[i][0] for p in per_seed) / len(per_seed)),
             round(sum(p[i][1] for p in per_seed) / len(per_seed), 2))
            for i in range(min(len(p) for p in per_seed))
        ]
    fig_dir = data_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    learning_curves(curves, fig_dir / f"{EXP}_learning_curves.png",
                    title=f"{EXP} learning curves", threshold=475.0)
    return runs


def _report(md_path: Path) -> str:
    return md_path.read_text(encoding="utf-8")


def build_state(data_dir: Path, thread_id: str) -> dict:
    runs = _make_runs(data_dir)
    return {
        "meta": {
            "thread_id": thread_id,
            "title": "（演示）PPO 裁剪系数敏感性",
            "question": "在 CartPole-v1 上，PPO 的裁剪系数 clip_eps 是否存在最优区间？比较 0.1 / 0.2 / 0.3 三水平的最终回报与稳定性。",
            "scenario": "rl",
            "created_ts": 1792800000.0,
        },
        "phase": "completed",
        "papers": [
            {"id": "arxiv:2504.08000", "title": "PPO 超参数敏感性实证研究", "year": 2025,
             "source": "arxiv", "url": "https://arxiv.org/abs/2504.08000",
             "pdf_path": "", "abstract": "系统评估 PPO 在经典控制任务上的超参数敏感性，裁剪系数在 0.1–0.3 区间内表现差异显著。"},
            {"id": "arxiv:2509.26300", "title": "策略优化中的信赖域与裁剪", "year": 2025,
             "source": "arxiv", "url": "https://arxiv.org/abs/2509.26300",
             "pdf_path": "", "abstract": "从信赖域角度分析裁剪目标，给出不同裁剪系数下的样本效率与稳定性权衡。"},
        ],
        "evidences": [
            {"id": "arxiv:2504.08000-ev1", "paper_id": "arxiv:2504.08000",
             "claim": "裁剪系数 0.2 在多数连续控制任务中稳健", "kind": "text", "page": 3,
             "quote": "clip ratio 0.2 yields the most stable returns across seeds",
             "anchor_verified": True},
            {"id": "arxiv:2504.08000-ev2", "paper_id": "arxiv:2504.08000",
             "claim": "过大的裁剪系数导致早期更新震荡", "kind": "text", "page": 5,
             "quote": "large clip ratios destabilize early updates", "anchor_verified": True},
            {"id": "arxiv:2509.26300-ev1", "paper_id": "arxiv:2509.26300",
             "claim": "裁剪系数与学习率存在交互效应", "kind": "method", "page": 4,
             "quote": "clip ratio interacts with learning rate", "anchor_verified": False},
        ],
        "hypotheses": [{
            "id": "H1",
            "statement": "clip_eps=0.2 的最终平均回报显著高于 0.1 与 0.3，且跨种子方差最小",
            "variables": {"round": 1, "status": "active", "evidence_ids":
                          ["arxiv:2504.08000-ev1", "arxiv:2504.08000-ev2"]},
            "expected_effect": "+10% 回报、方差下降 30%",
        }],
        "plan": {
            "id": EXP, "name": "PPO clip_eps 三水平对照", "env_id": "CartPole-v1",
            "algorithm": "PPO", "seeds": SEEDS,
            "dsl_json": json.dumps({
                "id": EXP, "name": "PPO clip_eps 三水平对照", "env_id": "CartPole-v1",
                "algorithm": "PPO",
                "arms": [
                    {"name": "clip_eps_0.2", "role": "control", "parameters": {"clip_eps": 0.2}},
                    {"name": "clip_eps_0.1", "role": "treatment", "parameters": {"clip_eps": 0.1}},
                    {"name": "clip_eps_0.3", "role": "treatment", "parameters": {"clip_eps": 0.3}},
                ],
                "seeds": SEEDS, "n_repeats": 2, "metrics": ["mean_return", "success_rate"],
                "power": {"suggested_repeats": 11},
            }, ensure_ascii=False, indent=2),
        },
        "runs": runs,
        "analyses": [{
            "hypothesis_id": "H1", "supported": True,
            "effect_summary": "0.1 组回报略高于 0.2 组，但方差更大；0.3 组显著劣于两组；H1 部分支持。",
            "statistical_tests": [
                {"name": "mannwhitneyu", "pair": "clip_eps_0.2 vs clip_eps_0.1", "p_value": 0.12},
                {"name": "cohens_d", "pair": "clip_eps_0.2 vs clip_eps_0.3", "value": 1.62},
                {"name": "bootstrap_diff_ci", "pair": "clip_eps_0.2 vs clip_eps_0.3",
                 "ci_low": 32.1, "ci_high": 88.4},
                {"name": "rigor", "pair": "all", "passed": False,
                 "flags": [{"code": "R01", "message": "每臂 2 粒种子，低于功效建议 11"}],
                 "supplementary_requests": ["按 R01 补做每臂 ≥11 粒种子后复检"]},
            ],
            "figures": [str(data_dir / "figures" / f"{EXP}_learning_curves.png")],
        }],
        "reviews": [{
            "round": 1, "decision": "approve",
            "comments": "结论与统计一致，已如实声明样本量局限（R01）；建议答辩前补做种子数。",
        }],
        "report": {
            "markdown": _report(ROOT / "docs" / "demo_report.md"),
            "claims": [{
                "claim": "clip_eps=0.3 显著劣于 0.2",
                "evidence_ids": ["arxiv:2504.08000-ev2", "arxiv:2509.26300-ev1"],
                "analysis_id": "H1",
            }],
            "references": ["arxiv:2504.08000", "arxiv:2509.26300"],
            "artifact_paths": [str(data_dir / "figures" / f"{EXP}_learning_curves.png")],
        },
        "decision_log": [
            {"ts": 1792800010.0, "node": "plan", "action": "plan-drafted", "detail": {"exp_id": EXP}},
            {"ts": 1792800900.0, "node": "analyze", "action": "stats-complete", "detail": {"supported": True}},
            {"ts": 1792801200.0, "node": "write", "action": "report-drafted",
             "detail": {"citation_coverage": 1.0}},
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--thread-id", default="demo-clip-eps")
    args = ap.parse_args()
    from robo_scientist.config import get_settings

    settings = get_settings()
    settings.ensure_dirs()
    data_dir = Path(settings.robo_data_dir)
    (ROOT / "docs").mkdir(parents=True, exist_ok=True)
    if not (ROOT / "docs" / "demo_report.md").exists():
        raise SystemExit("缺少 docs/demo_report.md（演示报告模板）")
    mem = open_memory()
    version = mem.save_state(args.thread_id, build_state(data_dir, args.thread_id),
                             phase="completed")
    mem.close()
    print(f"已写入演示项目 {args.thread_id}（快照 v{version}）→ {data_dir}")


if __name__ == "__main__":
    main()
