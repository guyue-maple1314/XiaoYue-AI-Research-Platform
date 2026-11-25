"""自修复闭环测试（TR-9.1 / TR-9.2）：3 类故障注入 + 正常 run 零误触发。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_servers.rl_lab.schemas import RunResult, RunSpec
from robo_scientist.repair.classifier import ErrorClass, classify_failure
from robo_scientist.repair.loop import RepairLoop
from robo_scientist.repair.patcher import apply_patch, env_candidates


class _Resp:
    def __init__(self, content: str) -> None:
        self.content = content


class FakeGateway:
    """记录调用、返回脚本化补丁（不真实调用 LLM）。"""

    def __init__(self, content: str = "") -> None:
        self.content = content
        self.calls: list[dict] = []

    async def chat(self, messages, **kwargs):  # noqa: ANN001
        self.calls.append({"messages": messages, "kwargs": kwargs})
        return _Resp(self.content)


def _spec(**overrides) -> RunSpec:
    base = dict(
        exp_id="RP", arm_name="fix", arm_role="control", seed=0,
        env_id="CartPole-v1", algorithm="PPO",
        parameters={"n_steps": 128, "batch_size": 64},
        total_timesteps=400, eval_episodes=3,
    )
    return RunSpec(**{**base, **overrides})


# ---------------------------------------------------------------- 分类器

def test_classify_three_categories():
    assert classify_failure(
        "VersionNotFound: Environment version v99 for environment CartPole doesn't exist"
    ) == ErrorClass.ENV_DEPENDENCY
    assert classify_failure(
        "AssertionError: The learning rate schedule must be a float or a callable, not abc"
    ) == ErrorClass.PARAMETER_CODE
    assert classify_failure(
        "ValueError: PotentialShaping 仅支持 MiniGrid 环境（需要 agent_pos/goal_pos）"
    ) == ErrorClass.PLAN_INFEASIBLE
    assert classify_failure("") == ErrorClass.UNKNOWN
    assert classify_failure("完全未知的玄学错误 xyz") == ErrorClass.UNKNOWN


def test_apply_patch_server_side_whitelist():
    spec = _spec()
    patch = {"action": "patch", "changes": {
        "env_id": "EvilEnv-v1", "algorithm": "SAC", "seed": 42,
        "remove_parameters": ["n_steps"],
    }}
    new_spec, diff = apply_patch(spec, patch)
    assert new_spec.env_id == "CartPole-v1"  # 白名单外 env 不生效
    assert new_spec.algorithm == "PPO"  # SAC 不支持
    assert new_spec.seed == 0  # seed 不可改
    assert "n_steps" not in new_spec.parameters  # 合法删除生效
    assert "dropped_by_server" in diff


def test_env_candidates_contains_core_envs():
    candidates = env_candidates()
    assert "CartPole-v1" in candidates
    assert any(c.startswith("MiniGrid-DoorKey") for c in candidates)
    assert all(c.startswith(("CartPole", "MountainCar", "LunarLander", "MiniGrid-")) for c in candidates)


# ---------------------------------------------------------------- 故障注入修复（TR-9.1）

async def test_fault_env_not_found_recovered(tmp_path: Path):
    """故障 1：env_id 不存在 → 补丁替换合法环境 → 重跑成功。"""
    gw = FakeGateway(json.dumps({
        "action": "patch",
        "changes": {"env_id": "CartPole-v1"},
        "reason": "环境版本不存在，回退到合法 id",
    }, ensure_ascii=False))
    loop = RepairLoop(gw, tmp_path)
    outcome = await loop.run(_spec(env_id="CartPole-v99"))
    assert outcome.status == "recovered", outcome.attempts
    assert outcome.rounds == 1
    assert outcome.error_class == "env_dependency"
    assert outcome.result is not None and outcome.result.spec.env_id == "CartPole-v1"
    log = json.loads(Path(outcome.log_path).read_text(encoding="utf-8"))
    assert log["attempts"][0]["class"] == "env_dependency"
    assert log["attempts"][0]["action"] == "patched"
    assert log["attempts"][0]["diff"]["env_id"] == ["CartPole-v99", "CartPole-v1"]
    assert len(gw.calls) == 1  # 一次补丁调用


async def test_fault_bad_parameter_recovered(tmp_path: Path):
    """故障 2：非法参数值 → 补丁删除该参数 → 重跑成功。"""
    gw = FakeGateway(json.dumps({
        "action": "patch",
        "changes": {"remove_parameters": ["learning_rate"]},
        "reason": "learning_rate 非法（字符串），删除后使用框架默认",
    }, ensure_ascii=False))
    loop = RepairLoop(gw, tmp_path)
    spec = _spec(parameters={"n_steps": 128, "batch_size": 64, "learning_rate": "abc"})
    outcome = await loop.run(spec)
    assert outcome.status == "recovered", outcome.attempts
    assert outcome.rounds == 1
    assert outcome.error_class == "parameter_code"
    assert outcome.result is not None
    assert "learning_rate" not in outcome.result.spec.parameters
    log = json.loads(Path(outcome.log_path).read_text(encoding="utf-8"))
    assert log["attempts"][0]["diff"]["remove_parameters"] == ["learning_rate"]


async def test_fault_plan_infeasible_escalates_without_llm(tmp_path: Path):
    """故障 3：方案不可行（shaping 用在非 MiniGrid）→ 直接升级 PI，不调用 LLM、不重跑。"""
    gw = FakeGateway("")  # 空响应；若被调用会抛解析失败 → 恰好可以证明未被调用
    loop = RepairLoop(gw, tmp_path)
    spec = _spec(reward_variant="shaping")
    outcome = await loop.run(spec)
    assert outcome.status == "escalated"
    assert outcome.rounds == 0
    assert outcome.error_class == "plan_infeasible"
    assert gw.calls == []
    log = json.loads(Path(outcome.log_path).read_text(encoding="utf-8"))
    assert log["attempts"][0]["action"] == "escalate-to-PI"


async def test_give_up_yields_exhausted(tmp_path: Path):
    """LLM 判定无法在参数层面修复 → exhausted（不假装修复）。"""
    gw = FakeGateway(json.dumps({"action": "give_up", "reason": "无法通过参数修复"}))
    loop = RepairLoop(gw, tmp_path)
    outcome = await loop.run(_spec(env_id="CartPole-v99"))
    assert outcome.status == "exhausted"
    assert outcome.rounds == 0
    log = json.loads(Path(outcome.log_path).read_text(encoding="utf-8"))
    assert log["attempts"][0]["action"] == "give-up"


# ---------------------------------------------------------------- 正常 run 零误触发（TR-9.2）

async def test_normal_run_no_patch(tmp_path: Path):
    gw = FakeGateway("SHOULD-NOT-BE-CALLED")
    loop = RepairLoop(gw, tmp_path)
    outcome = await loop.run(_spec())
    assert outcome.status == "success"
    assert outcome.rounds == 0
    assert gw.calls == []
    log = json.loads(Path(outcome.log_path).read_text(encoding="utf-8"))
    assert log["attempts"][0]["action"] == "none"
    assert log["final_status"] == "success"


async def test_ten_normal_runs_never_trigger_patch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """TR-9.2：10 次正常运行，补丁触发 = 0（用确定性假训练加速）。"""
    import robo_scientist.repair.loop as loop_mod

    def fake_train(spec: RunSpec, out_root, *, keep_model: bool = True) -> RunResult:  # noqa: ANN001
        return RunResult(spec=spec, status="success")

    monkeypatch.setattr(loop_mod, "train_and_eval", fake_train)
    gw = FakeGateway("SHOULD-NOT-BE-CALLED")
    loop = RepairLoop(gw, tmp_path)
    for i in range(10):
        outcome = await loop.run(_spec(seed=i))
        assert outcome.status == "success" and outcome.rounds == 0
    assert gw.calls == []