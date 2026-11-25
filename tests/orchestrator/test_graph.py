"""LangGraph 桩流水线：全流程、HITL、驳回修订、断点续跑。"""

from __future__ import annotations

from pathlib import Path

import pytest

from robo_scientist.config import Settings
from robo_scientist.orchestrator.events import EventBus, EventType
from robo_scientist.orchestrator.runner import ResearchRunner

QUESTION = "内在奖励能否提升 PPO 在 MiniGrid-DoorKey 上的样本效率？"
EXPECTED_PHASES = [
    "intake",
    "search",
    "read",
    "hypothesize",
    "plan",
    "approve",
    "execute",
    "analyze",
    "review",
    "write",
    "archive",
]


@pytest.fixture
async def make_runner(tmp_path: Path):
    runners: list[ResearchRunner] = []

    async def _make(*, auto_approve: bool = False, db_name: str = "cp.sqlite3"):
        settings = Settings(_env_file=None, robo_data_dir=tmp_path)
        runner = await ResearchRunner.create(
            settings,
            auto_approve=auto_approve,
            db_path=tmp_path / db_name,
        )
        runners.append(runner)
        return runner

    yield _make
    for r in runners:
        try:
            await r.close()
        except Exception:  # noqa: BLE001
            pass


async def test_full_run_auto_approve(make_runner) -> None:
    runner = await _a(make_runner, auto_approve=True)
    tid, snap = await runner.start(QUESTION)

    assert snap["phase"] == "completed"
    assert snap["next"] == []
    assert runner.bus.phase_sequence() == EXPECTED_PHASES

    s = snap["state"]
    assert len(s["papers"]) == 2
    assert len(s["evidences"]) == 2
    assert s["hypotheses"][-1]["id"] == "H1"
    assert s["plan"]["env_id"] == "MiniGrid-DoorKey-5x5-v0"
    assert len(s["runs"]) == 3
    assert s["analyses"][-1]["supported"] is True
    assert s["reviews"][-1]["decision"] == "approve"
    # claim↔evidence 证据链
    assert s["report"]["claims"][0]["evidence_ids"] == ["ev1", "ev2"]
    assert "假设" in s["report"]["markdown"]
    assert tid.startswith("rs-")


async def test_hitl_pauses_and_approves(make_runner) -> None:
    runner = await _a(make_runner, auto_approve=False)
    tid, snap = await runner.start(QUESTION)

    # 必须暂停在 approve，且携带方案供审批
    # interrupt 在 approve 节点提交前触发，state.phase 仍为上游 plan，
    # next=["approve"] 才是暂停位置的权威信号
    assert snap["interrupted"] is True
    assert snap["next"] == ["approve"]
    assert snap["phase"] == "plan"
    assert snap["interrupts"][0]["type"] == "approval_request"
    assert snap["interrupts"][0]["plan"]["env_id"] == "MiniGrid-DoorKey-5x5-v0"

    snap2 = await runner.decide(tid, "approve", reason="LGTM")
    assert snap2["phase"] == "completed"
    assert snap2["state"]["approval"]["reviewer"] == "human"

    types = [e.type for e in runner.bus.history]
    assert EventType.APPROVAL_REQUEST in types
    assert EventType.APPROVAL_RESULT in types


async def test_reject_routes_back_to_plan_then_approve(make_runner) -> None:
    runner = await _a(make_runner, auto_approve=False)
    tid, snap = await runner.start(QUESTION)
    assert snap["interrupted"] is True

    # 驳回 → 回 plan 修订 → 再次停在 approve
    snap_rejected = await runner.decide(tid, "reject", reason="样本量不足")
    assert snap_rejected["interrupted"] is True
    assert snap_rejected["next"] == ["approve"]
    assert snap_rejected["state"]["plan"]["revision"] == 1
    assert snap_rejected["state"]["revision_count"] == 2

    # 批准后才执行实验
    snap_final = await runner.decide(tid, "approve")
    assert snap_final["phase"] == "completed"
    assert len(snap_final["state"]["runs"]) == 3  # 驳回阶段未产生 run
    actions = [e["action"] for e in snap_final["state"]["decision_log"]]
    assert "human-reject" in actions and "human-approve" in actions


async def test_resume_after_process_restart(make_runner, tmp_path) -> None:
    """TR-3.1：模拟进程被 kill——旧 runner 关闭，新 runner 打开同一 checkpoint 库。"""
    r1 = await _a(make_runner, auto_approve=False)
    tid, snap = await r1.start(QUESTION)
    assert snap["interrupted"] is True
    await r1.close()

    settings = Settings(_env_file=None, robo_data_dir=tmp_path)
    r2 = await ResearchRunner.create(
        settings,
        auto_approve=False,
        db_path=tmp_path / "cp.sqlite3",
        bus=EventBus(),
    )
    try:
        restored = await r2.snapshot(tid)
        assert restored["interrupted"] is True
        assert restored["state"]["hypotheses"][-1]["id"] == "H1"

        done = await r2.decide(tid, "approve")
        assert done["phase"] == "completed"
        # 新进程只观察到恢复后的阶段事件
        assert r2.bus.phase_sequence() == [
            "execute",
            "analyze",
            "review",
            "write",
            "archive",
        ]
    finally:
        await r2.close()


async def test_list_threads(make_runner) -> None:
    runner = await _a(make_runner, auto_approve=True)
    t1, _ = await runner.start("问题 A")
    t2, _ = await runner.start("问题 B")
    threads = await runner.list_threads()
    ids = {t["thread_id"] for t in threads}
    assert {t1, t2} <= ids


async def _a(factory, **kwargs):
    """小辅助：让 fixture 工厂调用保持可读。"""
    return await factory(**kwargs)
