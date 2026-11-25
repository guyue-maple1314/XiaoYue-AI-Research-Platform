"""实验方案 DSL 的人类可读渲染（Markdown 表格），供 HITL 审批弹窗与报告使用。"""

from __future__ import annotations

from robo_scientist.planner.schemas import ExperimentDSL, ResearchHypothesis


def render_hypothesis(h: ResearchHypothesis) -> str:
    lines = [
        f"### 假设 {h.id}（PI 优先级 {h.priority}/10）",
        f"- **H1（备择）**：{h.statement}",
        f"- **H0（零假设）**：{h.null_hypothesis}",
        f"- **自变量**：{', '.join(h.independent_variables) or '—'}",
        f"- **因变量**：{', '.join(h.dependent_variables) or '—'}",
        f"- **控制变量**：{', '.join(h.controlled_variables) or '—'}",
        f"- **预期效应**：{h.expected_effect or '—'}",
        f"- **可证伪判据**：{h.falsification_criteria or '—'}",
        f"- **支撑证据**：{', '.join(h.evidence_ids) or '—'}",
        f"- **推理链**：{h.rationale or '—'}",
    ]
    return "\n".join(lines)


def render_design(dsl: ExperimentDSL) -> str:
    pc, budget = dsl.power, dsl.budget
    lines = [
        f"## 实验方案 {dsl.id}：{dsl.name}",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 场景 / 环境 | {dsl.scenario} / `{dsl.env_id}` |",
        f"| 算法 | {dsl.algorithm} |",
        f"| 关联假设 | {dsl.hypothesis_id} |",
        f"| 主指标 | **{dsl.primary_metric}** |",
        f"| 全部指标 | {', '.join(dsl.metrics)} |",
        f"| 统计检验 | {', '.join(dsl.statistical_tests)} |",
        f"| 种子（每臂重复） | {dsl.seeds}（n={dsl.n_repeats}） |",
        f"| 功效设定 | d≥{pc.min_effect_size}, α={pc.alpha}, power={pc.power} "
        f"→ 建议每臂 n≥{pc.suggested_repeats} |",
        f"| 预算 | {budget.total_timesteps} 步 / {budget.total_episodes} episode / "
        f"{budget.wallclock_minutes} 分钟 / max_runs={budget.max_runs} |",
        "",
        "### 实验臂",
        "| 臂 | 角色 | 参数 | 备注 |",
        "|---|---|---|---|",
    ]
    for arm in dsl.arms:
        params = ", ".join(f"{k}={v}" for k, v in arm.parameters.items()) or "—"
        lines.append(f"| {arm.name} | {arm.role} | {params} | {arm.notes or '—'} |")
    if dsl.param_grid:
        lines += ["", "### 超参扫描网格", "| 参数 | 取值 |", "|---|---|"]
        for k, vals in dsl.param_grid.items():
            lines.append(f"| {k} | {vals} |")
    if dsl.stopping_conditions:
        lines += ["", "### 停止条件", "| 指标 | 判定 | 阈值 | 最少观测 |", "|---|---|---|---|"]
        for sc in dsl.stopping_conditions:
            lines.append(f"| {sc.metric} | {sc.operator} | {sc.threshold} | {sc.min_episodes} |")
    if dsl.notes:
        lines += ["", f"> {dsl.notes}"]
    return "\n".join(lines)
