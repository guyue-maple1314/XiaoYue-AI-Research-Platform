"""实验方案静态预检（TR-7.1）：完整性、统计功效、混淆变量冲突——执行前拦截坏方案。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from robo_scientist.planner.power import suggested_repeats
from robo_scientist.planner.schemas import ExperimentDSL, ResearchHypothesis

Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class Violation:
    code: str
    severity: Severity
    message: str


def validate_hypothesis(h: ResearchHypothesis, known_evidence_ids: set[str]) -> list[Violation]:
    """假设可证伪性预检；known_evidence_ids 用于剔除幻觉证据引用。"""
    v: list[Violation] = []
    if not h.statement.strip():
        v.append(Violation("H001", "error", "H1 陈述为空"))
    if not h.null_hypothesis.strip():
        v.append(Violation("H002", "error", "H0 零假设为空"))
    if not h.independent_variables:
        v.append(Violation("H003", "error", "缺少自变量"))
    if not h.dependent_variables:
        v.append(Violation("H004", "error", "缺少因变量"))
    if not h.falsification_criteria.strip():
        v.append(Violation("H005", "error", "缺少可证伪判据"))
    if not h.expected_effect.strip():
        v.append(Violation("H006", "warning", "缺少预期效应方向/幅度"))
    if not h.evidence_ids:
        v.append(Violation("H007", "error", "假设无任何文献证据支撑"))
    unknown = [e for e in h.evidence_ids if e not in known_evidence_ids]
    if unknown:
        v.append(Violation("H008", "error", f"引用了不存在的证据 id：{unknown}"))
    if not 1 <= h.priority <= 10:
        v.append(Violation("H009", "warning", f"priority={h.priority} 超出 1-10"))
    return v


def _arm_diff_keys(dsl: ExperimentDSL) -> tuple[set[str], list[str]]:
    """对照组与处理组之间取值不同的参数键（= 实际被操纵的变量）。"""
    control = dsl.control_arm()
    if control is None or not dsl.treatment_arms():
        return set(), ["缺少对照组或处理组，无法比较臂间差异"]
    diff: set[str] = set()
    notes: list[str] = []
    for arm in dsl.treatment_arms():
        keys = set(control.parameters) | set(arm.parameters)
        for k in keys:
            if control.parameters.get(k) != arm.parameters.get(k):
                diff.add(k)
        # 同名但跨臂类型不一致（如 0 vs "off"）给警告但不阻断
    return diff, notes


def validate_dsl(dsl: ExperimentDSL, *, hypothesis: ResearchHypothesis | None = None) -> list[Violation]:
    """方案静态预检。error 级违规阻断执行；warning 仅提示。"""
    v: list[Violation] = []

    if not dsl.id.strip():
        v.append(Violation("D001", "error", "方案 id 为空"))
    if not dsl.hypothesis_id:
        v.append(Violation("D002", "error", "未关联假设 hypothesis_id"))
    if not dsl.env_id.strip():
        v.append(Violation("D003", "error", "env_id 为空"))
    if not dsl.algorithm.strip():
        v.append(Violation("D004", "error", "algorithm 为空"))

    controls = [a for a in dsl.arms if a.role == "control"]
    treatments = [a for a in dsl.arms if a.role == "treatment"]
    if not controls:
        v.append(Violation("D005", "error", "缺少对照组（control arm）"))
    if len(controls) > 1:
        v.append(Violation("D006", "error", f"对照组必须恰好 1 个，当前 {len(controls)} 个"))
    if not treatments:
        v.append(Violation("D007", "error", "缺少处理组（treatment arm）"))
    arm_names = [a.name for a in dsl.arms]
    if len(arm_names) != len(set(arm_names)):
        v.append(Violation("D008", "error", f"实验臂重名：{arm_names}"))

    # —— 混淆变量：臂间实际差异必须恰好等于假设声明的自变量 ——
    if controls and treatments:
        diff_keys, notes = _arm_diff_keys(dsl)
        for n in notes:
            v.append(Violation("D009", "warning", n))
        if hypothesis is not None:
            declared = set(hypothesis.independent_variables)
            undeclared = diff_keys - declared
            unmanipulated = declared - diff_keys
            if undeclared:
                v.append(Violation(
                    "D010", "error",
                    f"臂间存在未声明为自变量的差异参数（混淆变量）：{sorted(undeclared)}；"
                    "请在对照组固定该参数或把它列入自变量",
                ))
            if unmanipulated:
                v.append(Violation(
                    "D011", "error",
                    f"声明的自变量在任何臂间都没有取值差异（未操作化）：{sorted(unmanipulated)}",
                ))

    # —— 种子/重复与统计功效 ——
    if not dsl.seeds:
        v.append(Violation("D012", "error", "种子列表为空"))
    if len(dsl.seeds) != len(set(dsl.seeds)):
        v.append(Violation("D013", "error", "种子列表存在重复"))
    if dsl.n_repeats != len(dsl.seeds):
        v.append(Violation(
            "D014", "error",
            f"n_repeats={dsl.n_repeats} 与种子数 {len(dsl.seeds)} 不一致（每臂重复数=种子数）",
        ))
    pc = dsl.power
    if pc.min_effect_size <= 0 or not (0 < pc.alpha < 1) or not (0 < pc.power < 1):
        v.append(Violation("D015", "error", f"功效参数非法：{pc.model_dump()}"))
    else:
        need = suggested_repeats(pc.min_effect_size, pc.alpha, pc.power)
        if dsl.n_repeats < need:
            v.append(Violation(
                "D016", "error",
                f"每臂重复数 {dsl.n_repeats} < 功效建议 {need}（d={pc.min_effect_size}, "
                f"α={pc.alpha}, power={pc.power}）；检测不到声明效应量的方案不可执行",
            ))

    # —— 指标与检验 ——
    if not dsl.primary_metric:
        v.append(Violation("D017", "error", "未指定主指标 primary_metric"))
    if dsl.primary_metric and dsl.primary_metric not in dsl.metrics:
        v.append(Violation("D018", "error", f"主指标 {dsl.primary_metric!r} 不在 metrics 列表中"))
    if not dsl.metrics:
        v.append(Violation("D019", "error", "metrics 为空"))
    if not dsl.statistical_tests:
        v.append(Violation("D020", "error", "未指定统计检验方法"))

    # —— 预算与停止条件 ——
    if dsl.budget.total_timesteps <= 0 and dsl.budget.total_episodes <= 0:
        v.append(Violation("D021", "error", "预算缺少 total_timesteps/total_episodes（至少一项为正）"))
    if dsl.budget.wallclock_minutes <= 0:
        v.append(Violation("D022", "warning", "未设墙钟时间预算"))
    if not dsl.stopping_conditions:
        v.append(Violation("D023", "error", "缺少停止条件（防止实验无限运行）"))
    else:
        for sc in dsl.stopping_conditions:
            if not sc.metric:
                v.append(Violation("D024", "error", "存在 metric 为空的停止条件"))
            if sc.metric and sc.metric not in dsl.metrics:
                v.append(Violation("D025", "warning", f"停止条件指标 {sc.metric!r} 不在 metrics 中"))

    # —— 超参网格与臂参数一致性 ——
    arm_params = set()
    for a in dsl.arms:
        arm_params.update(a.parameters)
    unknown_grid = [k for k in dsl.param_grid if k not in arm_params]
    if unknown_grid:
        v.append(Violation("D026", "warning", f"param_grid 的键未出现在任何实验臂参数中：{unknown_grid}"))

    if dsl.budget.max_runs > 0:
        planned_runs = len(dsl.arms) * len(dsl.seeds)
        if planned_runs > dsl.budget.max_runs:
            v.append(Violation(
                "D027", "error",
                f"计划运行数 {planned_runs}（{len(dsl.arms)} 臂 × {len(dsl.seeds)} 种子）"
                f"超过预算上限 max_runs={dsl.budget.max_runs}",
            ))
    return v


def is_valid(violations: list[Violation]) -> bool:
    return not any(x.severity == "error" for x in violations)
