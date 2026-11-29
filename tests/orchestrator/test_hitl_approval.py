"""HITL 审批回归测试：可读载荷、修订自动放行、重复提交幂等、事件去重。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from robo_scientist.config import Settings
from robo_scientist.orchestrator.events import EventBus, EventType
from robo_scientist.orchestrator.nodes import StubNodes, _log
from robo_scientist.orchestrator.runner import ResearchRunner
from robo_scientist.orchestrator.state import ReviewVerdict

QUESTION = "内在奖励能否提升 PPO 在 MiniGrid-DoorKey 上的样本效率？"


async def _runner(tmp_path: Path, *, review_revise: bool = False) -> ResearchRunner:
    bus = EventBus()
    nodes = StubNodes(bus, auto_approve=False).as_dict()
    if review_revise:
        async def _review(state):  # noqa: ANN001
            return {
                "phase": "review",
                "reviews": [ReviewVerdict(round=1, decision="revise", comments="统计不显著，需补实验")],
                **_log("review", "forced-revise"),
            }

        nodes["review"] = _review
    runner = await ResearchRunner.create(
        Settings(_env_file=None, robo_data_dir=tmp_path),
        auto_approve=False,
        db_path=tmp_path / "cp.sqlite3",
        bus=bus,
        nodes=nodes,
    )
    return runner


async def test_approval_payload_is_readable(tmp_path: Path) -> None:
    """审批载荷必须是可读摘要，不得包含 dsl_json 原始串。"""
    runner = await _runner(tmp_path)
    try:
        _, snap = await runner.start(QUESTION)
        assert snap["interrupted"] is True
        payload = snap["interrupts"][0]
        text = json.dumps(payload, ensure_ascii=False)
        assert "dsl_json" not in text
        assert payload["type"] == "approval_request"
        assert payload["round"] == 1
        plan = payload["plan"]
        assert plan["env_id"] and plan["algorithm"]
        assert plan["arms"] and plan["seeds"] and plan["n_runs"] == len(plan["arms"]) * len(plan["seeds"])
        assert plan["metrics"]
        # 方案必须带一段人话说明，不能只有参数名和代码
        assert plan["narrative"]
        assert "实验怎么做" in plan["narrative"] and "跑多少" in plan["narrative"]
        assert "total_timesteps" not in plan["narrative"]
        assert len(text) < 2000, f"审批载荷过大：{len(text)} 字符"
    finally:
        await runner.close()


async def test_apply_to_revisions_auto_passes(tmp_path: Path) -> None:
    """勾选「后续修订自动放行」后，审稿驳回的修订方案不再二次打断。"""
    runner = await _runner(tmp_path, review_revise=True)
    try:
        tid, snap = await runner.start(QUESTION)
        assert snap["interrupted"] is True
        final = await runner.decide(tid, "approve", apply_to_revisions=True)
        assert final["phase"] == "completed"
        state = final["state"]
        assert len(state["reviews"]) == 2  # 两轮审稿均驳回
        assert state["revision_count"] == 2
        assert state["approval"]["apply_to_revisions"] is True

        # 只应有 1 次审批请求（恢复重跑产生的重复事件已被去重）
        requests = [e for e in runner.bus.history if e.type == EventType.APPROVAL_REQUEST]
        assert len(requests) == 1, [e.message for e in requests]
        results = [e for e in runner.bus.history if e.type == EventType.APPROVAL_RESULT]
        assert any("自动放行" in e.message for e in results)
    finally:
        await runner.close()


async def test_decide_is_idempotent(tmp_path: Path) -> None:
    """重复提交审批（前端连点/重复投递）不得报错或重复执行。"""
    runner = await _runner(tmp_path)
    try:
        tid, snap = await runner.start(QUESTION)
        assert snap["interrupted"] is True
        first = await runner.decide(tid, "approve")
        assert first["phase"] == "completed"
        second = await runner.decide(tid, "approve")  # 已无待审批中断
        assert second["phase"] == "completed"
        assert second["interrupted"] is False
    finally:
        await runner.close()


def test_approval_request_event_dedupe() -> None:
    """中断恢复会重跑节点：同内容 APPROVAL_REQUEST 只保留一条。"""
    bus = EventBus()
    payload = {"plan": {"env_id": "CartPole-v1"}, "round": 1}
    e1 = bus.emit(EventType.APPROVAL_REQUEST, phase="approve", message="待审批", data=payload)
    e2 = bus.emit(EventType.APPROVAL_REQUEST, phase="approve", message="待审批", data=payload)
    assert e1 is e2
    assert len([e for e in bus.history if e.type == EventType.APPROVAL_REQUEST]) == 1
    # 新一轮（内容不同）应正常记录
    bus.emit(EventType.APPROVAL_REQUEST, phase="approve", message="待审批", data={"round": 2})
    assert len([e for e in bus.history if e.type == EventType.APPROVAL_REQUEST]) == 2


@pytest.mark.parametrize("decision", ["reject"])
async def test_reject_still_requires_reapproval(tmp_path: Path, decision: str) -> None:
    """未勾选自动放行时，驳回 → 修订 → 仍需一次审批。"""
    runner = await _runner(tmp_path)
    try:
        tid, _ = await runner.start(QUESTION)
        snap = await runner.decide(tid, decision, reason="方案预算过高")
        assert snap["interrupted"] is True
        assert snap["interrupts"][0]["round"] == 2
    finally:
        await runner.close()


def test_oversized_plan_is_fitted_before_execution() -> None:
    """超限方案（3 臂 × 25 种子）必须在执行前收敛，而不是审批通过后抛错。"""
    from robo_scientist.orchestrator.real_nodes import fit_plan_to_guard
    from robo_scientist.planner.schemas import ArmConfig, Budget, ExperimentDSL

    dsl = ExperimentDSL(
        id="EXP-fit",
        name="规模收敛用例",
        env_id="MiniGrid-DoorKey-6x6-v0",
        algorithm="PPO",
        arms=[
            ArmConfig(name=f"arm{i}", role="control", parameters={"total_timesteps": 500_000})
            for i in range(3)
        ],
        seeds=list(range(25)),
        budget=Budget(total_timesteps=500_000, wallclock_minutes=240, max_runs=75),
        metrics=["success_rate"],
    )
    fitted, notes = fit_plan_to_guard(dsl, max_runs=16, max_steps=1_000_000)
    assert notes and "收敛" in notes[0]
    assert len(fitted.arms) * len(fitted.seeds) <= 16
    assert fitted.budget.max_runs == len(fitted.arms) * len(fitted.seeds)
    # 幂等：再收敛一次不应再改动
    again, notes2 = fit_plan_to_guard(fitted, max_runs=16, max_steps=1_000_000)
    assert notes2 == [] and again.seeds == fitted.seeds
