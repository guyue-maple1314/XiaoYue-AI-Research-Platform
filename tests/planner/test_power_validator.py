"""功效计算与方案/假设静态预检测试（TR-7.1 核心）。"""

from __future__ import annotations

import pytest

from robo_scientist.planner import design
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


# ------------------------------------------------ 方案确定性修复（D010/D011/D012-D016）


def _concept_hypothesis() -> ResearchHypothesis:
    """自变量是中文概念名（真实项目里常见），与 DSL 的英文参数键不同名。"""
    h = make_hypothesis()
    return h.model_copy(update={
        "independent_variables": ["控制策略（无控制器 vs 斜坡型参考 vs 所提逆模型控制）"],
        "controlled_variables": ["学习率"],
    })


def test_align_ivs_maps_concept_name_to_param_key():
    # 假设用中文概念名，DSL 用 control_strategy —— 反复生成也永远对不上，必须服务端对齐
    dsl = make_dsl().model_copy(update={"arms": [
        ArmConfig(name="baseline", role="control",
                  parameters={"control_strategy": "none", "lr": 2.5e-4, "clip_eps": 0.2}),
        ArmConfig(name="inverse-model", role="treatment",
                  parameters={"control_strategy": "inverse", "lr": 2.5e-4, "clip_eps": 0.2}),
    ]})
    hyp = _concept_hypothesis()
    before = {v.code for v in validate_dsl(dsl, hypothesis=hyp) if v.severity == "error"}
    assert "D010" in before and "D011" in before

    fixed_dsl, fixed_hyp, notes = design._align_ivs(dsl, hyp)
    after = {v.code for v in validate_dsl(fixed_dsl, hypothesis=fixed_hyp) if v.severity == "error"}
    assert "D010" not in after and "D011" not in after
    assert fixed_hyp.independent_variables == ["control_strategy"]
    assert "控制策略（无控制器 vs 斜坡型参考 vs 所提逆模型控制）" in fixed_hyp.controlled_variables
    assert notes


def test_align_ivs_pins_undeclared_confound_to_control_value():
    # 处理组偷改 lr：未声明 → 固定回对照值，而不是把 lr 变成自变量
    dsl = make_dsl()
    dsl.arms[1].parameters["lr"] = 1e-3
    assert "D010" in {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}

    fixed_dsl, fixed_hyp, notes = design._align_ivs(dsl, make_hypothesis())
    assert fixed_dsl.treatment_arms()[0].parameters["lr"] == 2.5e-4
    assert fixed_hyp.independent_variables == ["intrinsic_coef"]
    assert "D010" not in {v.code for v in validate_dsl(fixed_dsl, hypothesis=fixed_hyp) if v.severity == "error"}
    assert any("对照值" in n for n in notes)


def test_align_ivs_declares_structural_difference():
    # 只有处理组才有的参数（结构性差异）无法「固定成对照值」，补声明为自变量
    dsl = make_dsl().model_copy(update={"arms": [
        ArmConfig(name="baseline", role="control", parameters={"intrinsic_coef": 0.0}),
        ArmConfig(name="bonus+filter", role="treatment",
                  parameters={"intrinsic_coef": 0.01, "use_filter": True}),
    ]})
    fixed_dsl, fixed_hyp, _ = design._align_ivs(dsl, make_hypothesis())
    assert set(fixed_hyp.independent_variables) == {"intrinsic_coef", "use_filter"}
    assert "D010" not in {v.code for v in validate_dsl(fixed_dsl, hypothesis=fixed_hyp) if v.severity == "error"}


def test_power_consistency_fixes_seed_defects():
    # 重复种子 + n_repeats 与种子数不一致 + 重复数不足功效
    dsl = make_dsl(n_seeds=2).model_copy(update={"seeds": [0, 0, 1, 1], "n_repeats": 5})
    codes = {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert {"D013", "D014"} <= codes

    fixed = design._enforce_power_consistency(dsl)
    assert len(fixed.seeds) == len(set(fixed.seeds))
    assert fixed.n_repeats == len(fixed.seeds)
    after = {v.code for v in validate_dsl(fixed, hypothesis=make_hypothesis()) if v.severity == "error"}
    assert not ({"D012", "D013", "D014", "D016"} & after)


def test_power_consistency_fills_empty_seeds():
    dsl = make_dsl(n_seeds=3).model_copy(update={"seeds": [], "n_repeats": 0})
    assert "D012" in {v.code for v in validate_dsl(dsl, hypothesis=make_hypothesis()) if v.severity == "error"}
    fixed = design._enforce_power_consistency(dsl)
    assert fixed.seeds and fixed.n_repeats == len(fixed.seeds) >= 3


def test_normalize_env_replaces_invented_env_id():
    # 模型为陌生领域编造的环境 id 会让每个 run 都失败，规划阶段兜底到白名单
    dsl = make_dsl().model_copy(update={"env_id": "SBAR-WPT-Overshoot-v0", "algorithm": "RLS"})
    fixed, notes = design.normalize_env(dsl)
    assert fixed.env_id != "SBAR-WPT-Overshoot-v0"
    assert fixed.algorithm == "PPO"
    assert notes
    assert design.normalize_env(fixed)[1] == []  # 已合法则不再改动
