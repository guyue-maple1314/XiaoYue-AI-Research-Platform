"""T13 测试：引用审计、JSON 信封剥离、复现包导出、write 节点（8 节 + 行内引用 + 图表）。"""

from __future__ import annotations

import csv
import hashlib
import json

from robo_scientist.gateway.models import GatewayResponse, ModelRole
from robo_scientist.orchestrator.events import EventBus
from robo_scientist.orchestrator.real_nodes import (
    RealNodes,
    _unwrap_report_markdown,
)
from robo_scientist.orchestrator.state import (
    AnalysisResult,
    Evidence,
    ExperimentRun,
    ExperimentSpec,
    Hypothesis,
    Paper,
    ProjectMeta,
)
from robo_scientist.reporting import audit_report_text, export_repro_bundle
from robo_scientist.reporting.audit import audit_citations, extract_citations

# ---------------------------------------------------------------- audit

def test_audit_coverage_threshold_and_uncited_lines():
    md = "\n".join([
        "# 报告",
        "## 摘要",
        "实验表明方法显著优于基线 [arxiv:p1-ev1]。",
        "该策略降低了方差 [arxiv:p1-ev2]。",
        "学习率提升会导致训练不稳定。",
    ])
    ids = ["arxiv:p1-ev1", "arxiv:p1-ev2"]
    r = audit_report_text(md, ids)
    assert r["n_conclusion_lines"] == 3
    assert r["n_with_citation"] == 2
    assert r["coverage"] == round(2 / 3, 4)
    assert r["passed"] is False
    assert len(r["uncited_lines"]) == 1
    assert "学习率提升" in r["uncited_lines"][0]

    md2 = md.replace("训练不稳定。", "训练不稳定 [arxiv:p1-ev1]。")
    r2 = audit_report_text(md2, ids)
    assert r2["passed"] is True and r2["coverage"] == 1.0
    assert r2["n_uncited"] == 0


def test_audit_unknown_id_counts_as_uncovered():
    md = "结果表明处理组显著更好 [some-random-ref]。"
    r = audit_report_text(md, ["arxiv:p1-ev1"])
    assert r["n_conclusion_lines"] == 1
    assert r["n_with_citation"] == 0
    assert r["n_unresolved"] == 1
    assert r["passed"] is False


def test_audit_ignores_structure_lines():
    md = "\n".join([
        "| 臂 | 均值 |  # 表格行含「显著」字样但不应计入",
        "![图](x.png)  # 图片行也忽略",
        "普通结论表明差异显著 [arxiv:p1-ev1]。",
    ])
    r = audit_report_text(md, ["arxiv:p1-ev1"])
    assert r["n_conclusion_lines"] == 1
    assert r["passed"] is True


def test_extract_citations_basic():
    assert extract_citations("见 [arxiv:p1-ev1] 与 [arxiv:p2-ev3]") == [
        "arxiv:p1-ev1", "arxiv:p2-ev3"
    ]
    assert audit_citations("没有任何结论词的句子")["n_conclusion_lines"] == 0


# ---------------------------------------------------------------- 信封剥离

def test_unwrap_report_markdown():
    plain = "# 标题\n\n## 结果\n结论。"
    assert _unwrap_report_markdown(plain) == plain

    enveloped = '```json\n{"role": "PI", "report": "# 标题\n\n## 结果\n数据表明 X。"}\n```'
    assert _unwrap_report_markdown(enveloped).startswith("# 标题")

    nested = json.dumps({"report": {"markdown": "# 内\n结论表明显著。"}}, ensure_ascii=False)
    assert _unwrap_report_markdown(nested) == "# 内\n结论表明显著。"

    assert _unwrap_report_markdown("不是 JSON 但含 { 括号的正文") .startswith("不是 JSON")


# ---------------------------------------------------------------- 复现包

def _bundle_state() -> dict:
    return {
        "meta": {"thread_id": "t1", "title": "复现包测试", "question": "学习率影响？"},
        "hypotheses": [{"statement": "H1：3e-4 最优"}],
        "analyses": [{
            "supported": False,
            "statistical_tests": [{
                "name": "rigor", "passed": True, "flags": [], "supplementary_requests": [],
            }],
        }],
        "plan": {"id": "EXP-B", "dsl_json": json.dumps({"id": "EXP-B", "arms": []})},
        "evidences": [{
            "id": "arxiv:p1-ev1", "paper_id": "arxiv:p1", "page": 3, "kind": "text",
            "claim": "某结论", "anchor_verified": True,
        }],
        "report": {"markdown": "# 报告\n\n## 结论\n结果表明差异不显著 [arxiv:p1-ev1]。"},
    }


def test_export_repro_bundle_full_layout(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "EXP-B" / "base" / "seed0"
    run_dir.mkdir(parents=True)
    (run_dir / "metrics.json").write_text('{"mean_return": 1.2}', encoding="utf-8")
    with (run_dir / "curves.csv").open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows([["timesteps", "episode", "return", "length"], [100, 1, 1.0, 5]])
    (runs_root / "EXP-B" / "summary.json").write_text("{}", encoding="utf-8")

    fig = tmp_path / "fig.png"
    fig.write_bytes(b"\x89PNG\r\n\x1a\n fake")

    out = export_repro_bundle(
        _bundle_state(),
        out_root=tmp_path / "exports",
        repo_root=repo,
        name="b1",
        runs_root=runs_root,
        figures=[{"path": str(fig), "caption": "图1 学习曲线"}],
        timings={"run_dsl_demo": "4 runs ≈ 40 秒（测试机）"},
    )
    b = tmp_path / "exports" / "b1"
    expected = [
        "report.md", "report_executive_summary.md", "report_ppt_outline.md",
        "experiment/dsl.json", "RUNBOOK.md", "manifest.json",
        "environment/requirements-lock.txt", "environment/runtime.json",
        "environment/code_snapshot.json", "environment/docker_note.md",
        "figures/fig.png",
        "evidence_index.json",
        "runs/base/seed0/metrics.json", "runs/base/seed0/curves.csv", "runs/summary.json",
    ]
    for rel in expected:
        assert (b / rel).exists(), f"缺少产物 {rel}"
    ev_index = json.loads((b / "evidence_index.json").read_text(encoding="utf-8"))
    assert ev_index[0]["evidence_id"] == "arxiv:p1-ev1"
    assert ev_index[0]["cited_in_report"] is True
    assert "40 秒" in (b / "RUNBOOK.md").read_text(encoding="utf-8")
    assert json.loads((b / "experiment" / "dsl.json").read_text(encoding="utf-8"))["id"] == "EXP-B"

    manifest = json.loads((b / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["n_run_files"] == 3
    entry = next(f for f in manifest["files"] if f["path"] == "report.md")
    assert entry["sha256"] == hashlib.sha256((b / "report.md").read_bytes()).hexdigest()
    assert out["n_files"] == len(manifest["files"]) + 1  # manifest 自身计数 +1


# ---------------------------------------------------------------- write 节点

class ScriptedGateway:
    def __init__(self, contents: list[str]) -> None:
        self.contents = list(contents)
        self.calls: list[dict] = []

    async def chat(self, messages, **kwargs):  # noqa: ANN001
        self.calls.append({"messages": messages, "kwargs": kwargs})
        content = self.contents.pop(0) if self.contents else ""
        return GatewayResponse(
            content=content, model="fake", role=kwargs.get("role", ModelRole.PLANNER)
        )


def _meta() -> ProjectMeta:
    return ProjectMeta(thread_id="t1", title="t", question="PPO 学习率影响？", scenario="rl")


_DRAFT_V1 = """# 学习率影响报告

## 摘要
初步结果表明学习率显著提升回报。

## 相关工作
已有工作讨论过学习率调节。

## 假设与方法
检验 H1。

## 实验设置
三臂两种子。

## 结果
数据表明处理组优于对照组 [arxiv:p1-ev1]。

## 讨论
样本量小，存在局限。

## 结论
证据证明假设方向成立 [arxiv:p1-ev1]。

## 参考文献
arxiv:p1　某论文
"""

_DRAFT_V2 = _DRAFT_V1.replace(
    "初步结果表明学习率显著提升回报。",
    "初步结果表明学习率显著提升回报 [arxiv:p1-ev1]。",
)


async def test_write_node_envelope_unwrap_citation_repair_and_figures(tmp_path):
    # 4 个成功 run（2 臂 × 2 种子），每个带 curves.csv
    runs = []
    for arm in ("base", "treat"):
        for seed in (0, 1):
            curves = tmp_path / f"{arm}-{seed}-curves.csv"
            with curves.open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["timesteps", "episode", "return", "length"])
                w.writerows([[100, 1, 10.0 + seed, 5], [200, 2, 12.0 + seed, 6]])
            runs.append(ExperimentRun(
                id=f"EXP1/{arm}/seed{seed}", spec_id="EXP1", seed=seed, status="success",
                metrics={"mean_return": 100.0 + seed + (10 if arm == "treat" else 0)},
                artifacts=[str(curves)],
            ))

    gw = ScriptedGateway([_DRAFT_V1, _DRAFT_V2])
    nodes = RealNodes(EventBus(), gw, data_dir=tmp_path / "data")
    state = {
        "meta": _meta(),
        "hypotheses": [Hypothesis(
            id="H1", statement="3e-4 最优",
            variables={"evidence_ids": ["arxiv:p1-ev1"]}, expected_effect="+10%",
        )],
        "evidences": [Evidence(
            id="arxiv:p1-ev1", paper_id="arxiv:p1", claim="3e-4 在多数任务稳健",
            kind="text", page=2, anchor_verified=True,
        )],
        "papers": [Paper(id="arxiv:p1", title="某论文")],
        "analyses": [AnalysisResult(
            hypothesis_id="H1", supported=False, effect_summary="未支持，样本量不足",
            statistical_tests=[{"name": "rigor", "passed": False, "flags": []}],
        )],
        "plan": ExperimentSpec(
            id="EXP1", name="t", env_id="CartPole-v1", algorithm="PPO",
            seeds=[0, 1], dsl_json=json.dumps({"id": "EXP1"}),
        ),
        "runs": runs,
        "reviews": [],
    }
    out = await nodes.write(state)
    report = out["report"]

    # 两次调用：初稿 + 引用修复
    assert len(gw.calls) == 2
    assert gw.calls[1]["kwargs"]["purpose"] == "report-citation-repair"
    # 修复版被采用：覆盖率 100%
    assert report.markdown.count("arxiv:p1-ev1") >= 3
    assert out["decision_log"][-1].detail["citation_coverage"] == 1.0
    # 图表已生成并内嵌（相对路径）
    assert (tmp_path / "data" / "figures" / "EXP1_learning_curves.png").exists()
    assert (tmp_path / "data" / "figures" / "EXP1_boxplot.png").exists()
    assert "figures/EXP1_learning_curves.png" in report.markdown
    assert "figures/EXP1_boxplot.png" in report.markdown
    # 8 节齐全
    for sec in ("摘要", "相关工作", "假设与方法", "实验设置", "结果", "讨论", "结论", "参考文献"):
        assert f"## {sec}" in report.markdown


async def test_write_node_unwraps_json_envelope(tmp_path):
    gw = ScriptedGateway([json.dumps({
        "role": "PI",
        "report": "# JSON 信封报告\n\n## 结论\n结果表明效应显著 [arxiv:p1-ev1]。\n",
    }, ensure_ascii=False)])
    nodes = RealNodes(EventBus(), gw, data_dir=tmp_path / "data")
    state = {
        "meta": _meta(),
        "hypotheses": [Hypothesis(id="H1", statement="s", variables={}, expected_effect="+")],
        "evidences": [Evidence(
            id="arxiv:p1-ev1", paper_id="arxiv:p1", claim="c", kind="text", page=1,
        )],
        "papers": [],
        "analyses": [],
        "runs": [],
        "reviews": [],
    }
    out = await nodes.write(state)
    assert out["report"].markdown.startswith("# JSON 信封报告")
    assert not out["report"].markdown.strip().startswith("{")
