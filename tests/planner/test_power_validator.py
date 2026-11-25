"""功效计算与方案/假设静态预检测试（TR-7.1 核心）。"""

from __future__ import annotations

import pytest

from robo_scientist.planner.power import suggested_repeats
from robo_scientist.planner.schemas import (
    ArmConfig,
    Budget,
    ExperimentDSL,
    PowerConfig,
    ResearchHypothesis,
    StoppingCondition,
)
from robo_scientist.planner.validator import is_valid, validate_dsl, validate_hypothesis


def test_suggested_repeats_classic_values():
    # d=0.8, α=0.05, power=0.8 经典值 ≈25（正态近似），G*Power 26
    assert 24 <= suggested_repeats(0.8) <= 26
    # 大效应所需种子显著更少
    assert suggested_repeats(1.5) < suggested_repeats(0.8)
    # 下限 3
    assert suggested_repeats(5.0) == 3


@pytest.mark.parametrize("d,alpha,power", [(0, 0.05, 0.8), (0.8, 0, 0.8), (0.8, 0.05, 1.0)])
def test_suggested_repeats_invalid_args(d, alpha, power):
    with pytest.raises(ValueError):
        suggested_repeats(d, alpha, power)


def make_hypothesis() -> ResearchHypothesis:
    return ResearchHypothesis(
        id="H1",
        statement="内在奖励使达到阈值步数减少 30%",
        null_hypothesis="两组步数无显著差异",
        independent_variables=["intrinsic_coef"],
        dependent_variables=["steps_to_threshold", "success_rate"],
        controlled_variables=["lr", "clip_eps"],
        expected_effect="步数 -30%，成功率不降",
        falsification_criteria="mannwhitneyu p>0.05 或减少 <10% 则拒绝 H1",
        evidence_ids=["ev1"],
        rationale="证据表明该环境探索受限",
        priority=8,
    )


def make_dsl(*, n_seeds: int = 8, effect: float = 1.5) -> ExperimentDSL:
    seeds = list(range(n_seeds))
    return ExperimentDSL(
        id="EXP-1",
        name="intrinsic-reward-test",
        hypothesis_id="H1",
        env_id="MiniGrid-DoorKey-5x5-v0",
        algorithm="PPO",
        arms=[
            ArmConfig(name="baseline", role="control",
                      parameters={"lr": 2.5e-4, "clip_eps": 0.2, "intrinsic_coef": 0.0}),
            ArmConfig(name="count-bonus", role="treatment",
                      parameters={"lr": 2.5e-4, "clip_eps": 0.2, "intrinsic_coef": 0.01}),
        ],
        seeds=seeds,
        n_repeats=n_seeds,
        primary_metric="steps_to_threshold",
        metrics=["steps_to_threshold", "success_rate"],
        statistical_tests=["mannwhitneyu"],
        power=PowerConfig(min_effect_size=effect, alpha=0.05, power=0.8, suggested_repeats=n_seeds),
        budget=Budget(total_timesteps=100_000, wallclock_minutes=30, max_runs=16),
        stopping_conditions=[
            StoppingCondition(metric="success_rate", operator=">=", threshold=0.9, min_episodes=100)
        ],
    )


def test_valid_design_passes():
    dsl = make_dsl()
    violations = validate_dsl(dsl, hypothesis=make_hypothesis())
    errors = [v for v in violations if v.severity == "error"]
    assert errors == [], errors
    assert is_valid(violations)


def test_single_seed_blocked_by_power():
    # TR-7.1 明确场景：仅 1 个种子必须被拦截
    dsl = make_dsl(n_seeds=1)
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert "D016" in codes  # 功效不足


def test_missing_control_and_treatment():
    dsl = make_dsl().model_copy(update={"arms": [
        ArmConfig(name="only", role="treatment", parameters={"a": 1})
    ]})
    codes = {v.code for v in validate_dsl(dsl) if v.severity == "error"}
    assert "D005" in codes


def test_confounding_variable_blocked():
    # 处理组除 intrinsic_coef 外还偷改了 lr（混淆变量），且声明的 IV 未覆盖它
    dsl = make_dsl()
    dsl.arms[1].parameters["lr"] = 1e-3
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert "D010" in codes


def test_declared_iv_not_manipulated():
    # 假设声明 intrinsic_coef 为自变量，但两臂参数完全相同
    dsl = make_dsl()
    dsl.arms[1].parameters["intrinsic_coef"] = 0.0
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert "D011" in codes


def test_primary_metric_not_in_metrics():
    dsl = make_dsl().model_copy(update={"primary_metric": "nonexistent"})
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert "D018" in codes


def test_duplicate_seeds_and_repeat_mismatch():
    dsl = make_dsl().model_copy(update={"seeds": [0, 0, 1, 1, 2, 2, 3, 3]})
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert {"D013", "D014"} & codes


def test_budget_and_stopping_required():
    dsl = make_dsl().model_copy(update={
        "budget": Budget(total_timesteps=0, total_episodes=0),
        "stopping_conditions": [],
    })
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert "D021" in codes and "D023" in codes


def test_max_runs_exceeded():
    dsl = make_dsl().model_copy(update={
        "budget": Budget(total_timesteps=100_000, max_runs=2)
    })
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert "D027" in codes


def test_hypothesis_validation():
    h = make_hypothesis()
    assert validate_hypothesis(h, {"ev1"}) == []
    # 幻觉证据 id
    bad = h.model_copy(update={"evidence_ids": ["ev-ghost"]})
    assert any(v.code == "H008" for v in validate_hypothesis(bad, {"ev1"}))
    # 缺判据/缺变量
    incomplete = h.model_copy(update={
        "falsification_criteria": "", "independent_variables": [], "evidence_ids": []
    })
    codes = {v.code for v in validate_hypothesis(incomplete, {"ev1"}) if v.severity == "error"}
    assert {"H003", "H005", "H007"} <= codes
