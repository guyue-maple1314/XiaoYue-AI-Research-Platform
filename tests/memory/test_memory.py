"""T14 测试：记忆库持久化、重启恢复（TR-14.1）、谱系查询（TR-14.2）、证据链与检索。"""

from __future__ import annotations

from pathlib import Path

import pytest

from robo_scientist.config import Settings
from robo_scientist.memory import ResearchMemory, get_vector_index
from robo_scientist.orchestrator.runner import ResearchRunner

QUESTION = "内在奖励能否提升 PPO 在 MiniGrid-DoorKey 上的样本效率？"


def _state(**over) -> dict:
    s: dict = {
        "meta": {
            "thread_id": "t1", "title": "PPO 裁剪系数", "question": "clip_eps 最优区间？",
            "scenario": "rl", "created_ts": 1.0,
        },
        "phase": "completed",
        "papers": [{
            "id": "arxiv:p1", "title": "P1", "year": 2024, "source": "arxiv", "url": "",
            "pdf_path": "", "abstract": "abstract",
        }],
        "evidences": [{
            "id": "arxiv:p1-ev1", "paper_id": "arxiv:p1", "claim": "3e-4 在多数任务稳健",
            "quote": "clip eps 0.2 is robust", "kind": "text", "page": 2,
            "anchor_verified": True,
        }, {
            "id": "arxiv:p1-ev2", "paper_id": "arxiv:p1", "claim": "回放库容量影响稳定性",
            "quote": "replay buffer size matters", "kind": "text", "page": 4,
            "anchor_verified": False,
        }],
        "hypotheses": [{
            "id": "H1", "statement": "clip_eps=0.2 最优",
            "variables": {"round": 1, "status": "active"}, "expected_effect": "+10%",
        }],
        "runs": [{
            "id": "EXP/a/seed0", "spec_id": "EXP", "seed": 0, "status": "success",
            "metrics": {"mean_return": 1.0}, "hypothesis_id": "H1",
        }],
        "analyses": [{
            "hypothesis_id": "H1", "supported": False, "effect_summary": "未支持",
            "statistical_tests": [{
                "name": "rigor", "passed": False,
                "flags": [{"code": "R01", "message": "种子不足"}],
                "supplementary_requests": ["补到 ≥11 粒种子"],
            }],
        }],
        "reviews": [{"round": 1, "decision": "revise", "comments": "种子不足"}],
        "report": {
            "markdown": "# 报告", "claims": [{
                "claim": "clip_eps=0.2 最优", "evidence_ids": ["arxiv:p1-ev1"],
                "analysis_id": "H1",
            }],
            "references": ["arxiv:p1"],
        },
        "decision_log": [{"ts": 1.0, "node": "plan", "action": "plan-drafted", "detail": {}}],
    }
    s.update(over)
    return s


@pytest.fixture
def mem(tmp_path: Path) -> ResearchMemory:
    m = ResearchMemory(tmp_path / "db" / "memory.sqlite3")
    yield m
    m.close()


def test_create_project_placeholder_visible(mem: ResearchMemory) -> None:
    """排队期间先落占位项目：列表立即可见，且不会被后续占位覆盖。"""
    mem.create_project("rs-queued", title="排队项目", question="clip_eps 最优区间？")
    items = mem.list_projects()
    assert items[0]["thread_id"] == "rs-queued"
    assert items[0]["phase"] == "queued"
    assert items[0]["title"] == "排队项目"

    mem.create_project("rs-queued", title="不应覆盖", question="另一个问题")
    assert mem.get_project("rs-queued")["title"] == "排队项目"


# ---------------------------------------------------------------- 持久化与恢复

async def test_restart_restores_state_and_records(tmp_path: Path) -> None:
    """TR-14.1：中断→重启后状态/文献/证据/run/审稿意见完整一致。"""
    settings = Settings(_env_file=None, robo_data_dir=tmp_path)
    db = tmp_path / "db"
    mem1 = ResearchMemory(db / "memory.sqlite3")
    r1 = await ResearchRunner.create(
        settings, auto_approve=True, db_path=db / "cp.sqlite3", memory=mem1
    )
    tid, snap1 = await r1.start(QUESTION)
    await r1.close()
    mem1.close()

    # 模拟进程重启：全新 runner + 全新记忆实例（只有磁盘文件在）
    mem2 = ResearchMemory(db / "memory.sqlite3")
    r2 = await ResearchRunner.create(
        settings, auto_approve=True, db_path=db / "cp.sqlite3", memory=mem2
    )
    snap2 = await r2.snapshot(tid)
    await r2.close()

    for key in ("papers", "evidences", "hypotheses", "runs", "analyses", "reviews", "report"):
        assert snap2["state"][key] == snap1["state"][key], f"{key} 重启后不一致"
    assert snap2["phase"] == snap1["phase"] == "completed"

    restored = mem2.load_state(tid)
    assert restored is not None
    assert restored["report"]["claims"][0]["evidence_ids"] == ["ev1", "ev2"]
    assert restored["reviews"][-1]["decision"] == "approve"
    assert len(mem2.list_projects()) == 1
    proj = mem2.get_project(tid)
    assert proj and proj["n_papers"] == 2 and proj["n_runs"] == 3
    assert [v["version"] for v in mem2.snapshot_versions(tid)] == [1]
    mem2.close()


def test_state_snapshot_versions(mem: ResearchMemory) -> None:
    assert mem.save_state("t1", _state()) == 1
    assert mem.save_state("t1", _state(phase="review")) == 2
    versions = mem.snapshot_versions("t1")
    assert [v["version"] for v in versions] == [1, 2]
    assert mem.get_project("t1")["phase"] == "review"  # type: ignore[index]


# ---------------------------------------------------------------- 谱系（TR-14.2）

def test_hypothesis_lineage_and_run_derivation(mem: ResearchMemory) -> None:
    mem.save_state("t1", _state())
    mem.save_state("t1", _state(hypotheses=[
        {"id": "H1", "statement": "旧版本", "variables": {"round": 1}},
        {"id": "H2", "statement": "新版本", "variables": {"round": 2}},
    ]))
    mem.supersede_hypothesis("t1", "H1", "H2")

    chain = mem.hypothesis_lineage("t1", "H2")
    assert [c["id"] for c in chain] == ["H1", "H2"]
    assert chain[0]["superseded_by"] == "H2"

    mem.save_state("t1", _state(runs=[
        {"id": "EXP/a/seed0", "seed": 0, "status": "failed", "hypothesis_id": "H2"},
        {"id": "EXP/a/seed0-rerun", "seed": 0, "status": "success", "hypothesis_id": "H2"},
    ]))
    mem.record_rerun("t1", "EXP/a/seed0", "EXP/a/seed0-rerun")
    runs = mem.derived_chain("t1", "EXP/a/seed0-rerun")
    assert [r["id"] for r in runs] == ["EXP/a/seed0", "EXP/a/seed0-rerun"]
    assert runs[-1]["status"] == "success"


# ---------------------------------------------------------------- 证据链与检索

def test_claim_sources_graph_and_search(mem: ResearchMemory) -> None:
    mem.save_state("t1", _state())
    srcs = mem.claim_sources("t1", "H1")
    assert srcs and srcs[0]["evidence_id"] == "arxiv:p1-ev1"
    assert srcs[0]["paper_id"] == "arxiv:p1" and srcs[0]["anchor_verified"] == 1

    graph = mem.export_graph("t1")
    kinds = {n["kind"] for n in graph["nodes"]}
    assert {"hypothesis", "run", "evidence"} <= kinds
    edge_kinds = {e["kind"] for e in graph["edges"]}
    assert {"tests", "supports", "cited-by"} <= edge_kinds

    hits = mem.search_evidence("t1", "回放库容量与稳定性", k=1)
    assert hits and hits[0]["id"] == "arxiv:p1-ev2"  # 语义相近的证据排第一
    assert mem.vectors.count("t1") == 2


def test_vector_index_persists_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "vec.sqlite3"
    idx = get_vector_index(path)
    idx.add("c", ["a", "b"], ["强化学习 学习率 稳定性", "机器人 导航 规划器"])
    idx.close()
    idx2 = get_vector_index(path)
    assert idx2.count("c") == 2
    assert idx2.search("c", "学习率 稳定性", k=1)[0]["id"] == "a"
    with pytest.raises(ImportError, match="chromadb"):
        get_vector_index(tmp_path / "chroma", kind="chroma")


# ---------------------------------------------------------------- 未决事项与继续研究

def test_pending_items_and_resume_brief(mem: ResearchMemory) -> None:
    mem.save_state("t1", _state())
    items = mem.pending_items("t1")
    kinds = {i["kind"] for i in items}
    assert kinds == {"review", "supplement"}  # 审稿 revise + 补实验请求
    assert any("11" in i["text"] for i in items if i["kind"] == "supplement")

    mem.save_state("t1-fresh", _state(
        phase="analyze", reviews=[], analyses=[], report={"markdown": ""},
        hypotheses=[{"id": "H9", "statement": "新假设", "variables": {}}], runs=[],
    ))
    kinds2 = {i["kind"] for i in mem.pending_items("t1-fresh")}
    assert kinds2 == {"hypothesis", "report", "phase"}

    brief = mem.resume_brief("t1-fresh")
    assert "继续研究" in brief and "未决事项" in brief and "下一步建议" in brief
    assert "H9" in brief
