"""实验方案规划器（FR-14）：选中假设 → 可执行实验 DSL；静态预检由调用方执行。"""

from __future__ import annotations

import json
from typing import Any

from robo_scientist.figure_pipeline.extract import loads_lenient_json
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.gateway.models import ModelRole
from robo_scientist.orchestrator.state import Evidence
from robo_scientist.planner.hypothesis import render_evidence_context
from robo_scientist.planner.power import suggested_repeats
from robo_scientist.planner.schemas import ExperimentDSL, ResearchHypothesis

DESIGN_SYSTEM_PROMPT = """你是实验工程师。把已批准假设转成可执行的实验方案 DSL（JSON）。硬性要求：
1. arms：恰好 1 个对照组（role="control"）+ ≥1 个处理组（role="treatment"）；对照组与处理组的参数必须显式写全，
   两者【取值不同的参数键】必须恰好等于假设的 independent_variables——其它所有参数（学习率、网络结构、预算等）组间完全一致，杜绝混淆变量。
2. seeds 与 n_repeats：每臂重复数=种子数，必须达到功效要求。功效公式 n≈2((z_{1-α/2}+z_{1-β})/d)^2，
   并在 power.suggested_repeats 回填你计算的值（d=min_effect_size，取假设预期的最小可检测效应，通常 0.5-1.5；
   d=0.8/α=0.05/power=0.8 时 n≈25；d=1.5 时 n≈8；n 下限 3）。CPU 演示场景可声明较大的 d（如 1.2-1.5）以控制耗时，但不得低于 3。
3. metrics：含假设的全部 dependent_variables；primary_metric 是其中用于主要判定的一个。
4. statistical_tests：从 ["t_test","mannwhitneyu","wilcoxon","kruskal_wallis","anova","bootstrap","permutation","chi2"] 中选 1-3 个（RL 种子少优先 mannwhitneyu/permutation；三组及以上比较可用 kruskal_wallis）。
5. budget：total_timesteps（RL 环境步）与 wallclock_minutes 给正整数；max_runs 留足 臂数×种子数。
6. stopping_conditions：≥1 条（指标收敛/达到阈值/预算耗尽）。
7. scenario：rl；env_id 用合法 Gymnasium/MiniGrid id（如 MiniGrid-DoorKey-5x5-v0、CartPole-v1、LunarLander-v2）；
   algorithm 用 PPO/A2C/DQN 之一；param_grid 仅列需要扫描的参数（键必须出现在某臂 parameters 中）。
8. id 用 EXP- 前缀的短 slug；hypothesis_id 必须等于输入假设的 id。
严格只输出 JSON，第一个字符必须是 {。JSON 字符串值内严禁出现英文半角双引号，引用/强调一律用中文「」；字符串内不得有裸换行。schema：
{
  "id": "EXP-...", "name": "...", "scenario": "rl", "hypothesis_id": "...",
  "env_id": "...", "algorithm": "PPO|A2C|DQN",
  "arms": [{"name": "baseline", "role": "control", "parameters": {...}, "notes": ""},
           {"name": "...", "role": "treatment", "parameters": {...}}],
  "param_grid": {"clip_eps": [0.1, 0.2, 0.3]},
  "seeds": [0, 1, 2], "n_repeats": 3,
  "primary_metric": "...", "metrics": ["..."],
  "statistical_tests": ["mannwhitneyu"],
  "power": {"min_effect_size": 1.2, "alpha": 0.05, "power": 0.8, "suggested_repeats": 8},
  "budget": {"total_timesteps": 100000, "total_episodes": 0, "wallclock_minutes": 30, "max_runs": 24},
  "stopping_conditions": [{"metric": "success_rate", "operator": ">=", "threshold": 0.9, "min_episodes": 100}],
  "notes": "..."
}"""


def parse_design_json(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"未找到 JSON: {text[:200]}")
    body = text[start : end + 1]
    return loads_lenient_json(body)


async def generate_design(
    gateway: ModelGateway,
    hypothesis: ResearchHypothesis,
    evidences: list[Evidence],
    *,
    scenario: str = "rl",
    extra_instruction: str = "",
) -> ExperimentDSL:
    """为单条假设生成实验方案 DSL（未做静态预检；调用方应用 validate_dsl）。

    extra_instruction 用于修订轮把静态预检违规反馈给模型。
    """
    evidence_block = render_evidence_context(evidences) or "（无）"
    h_json = hypothesis.model_dump_json(indent=2)
    revision = f"\n\n上一版方案未通过静态预检，必须修复以下问题后重新输出完整 JSON：\n{extra_instruction}" if extra_instruction else ""
    prompt = (
        f"场景：{scenario}\n\n已批准假设：\n{h_json}\n\n相关证据：\n{evidence_block}\n\n"
        f"请设计实验方案。{revision}\n\n{DESIGN_SYSTEM_PROMPT}"
    )
    resp = await gateway.chat(
        [{"role": "user", "content": prompt}],
        role=ModelRole.PLANNER,
        temperature=0.3,
        max_tokens=4096,
        thinking=False,
        purpose="experiment-design",
    )
    try:
        payload = parse_design_json(resp.content)
    except (ValueError, json.JSONDecodeError):
        resp = await gateway.chat(
            [{"role": "user", "content": prompt + "\n\n再次强调：直接输出 JSON，第一个字符必须是 {，禁止思考过程。"}],
            role=ModelRole.PLANNER,
            temperature=0.3,
            max_tokens=4096,
            thinking=False,
            use_cache=False,
            purpose="experiment-design-retry",
        )
        payload = parse_design_json(resp.content)

    dsl = ExperimentDSL(**payload)
    return _enforce_power_consistency(dsl)


def _enforce_power_consistency(dsl: ExperimentDSL) -> ExperimentDSL:
    """功效相关字段的服务端权威兜底。

    功效公式是闭式计算，不信任模型算术：suggested_repeats 一律按公式重算；
    n_repeats/seeds 不足时确定性补齐；max_runs 与 臂数×种子数 对齐。改动留痕于 notes。
    """
    notes: list[str] = []
    pc = dsl.power
    if pc.min_effect_size > 0 and 0 < pc.alpha < 1 and 0 < pc.power < 1:
        need = suggested_repeats(pc.min_effect_size, pc.alpha, pc.power)
        if pc.suggested_repeats != need:
            dsl = dsl.model_copy(update={"power": pc.model_copy(update={"suggested_repeats": need})})
            notes.append(f"suggested_repeats 按功效公式重算为 {need}")
        if dsl.n_repeats < need:
            start = max(dsl.seeds) + 1 if dsl.seeds else 0
            seeds = list(dsl.seeds) + list(range(start, start + (need - dsl.n_repeats)))
            dsl = dsl.model_copy(update={"n_repeats": need, "seeds": seeds})
            notes.append(f"n_repeats/seeds 按功效要求补齐至 {need}")
    planned = len(dsl.arms) * dsl.n_repeats
    if dsl.budget.max_runs > 0 and planned > dsl.budget.max_runs:
        dsl = dsl.model_copy(update={"budget": dsl.budget.model_copy(update={"max_runs": planned})})
        notes.append(f"max_runs 上调至 {planned}（臂数×种子数）")
    if notes:
        dsl = dsl.model_copy(update={"notes": (dsl.notes + "\n[服务端权威兜底] " + "；".join(notes)).strip()})
    return dsl


def _reconcile_ivs(
    dsl: ExperimentDSL, hypothesis: ResearchHypothesis
) -> tuple[ResearchHypothesis, list[str]]:
    """声明的自变量若在全部臂间恒定，移到控制变量（PI 核对职责）。

    典型场景：假设声明 kl_coef 为自变量，但标准 PPO 与去裁剪变体都不加 KL 惩罚，
    模型正确地保持 kl_coef=0 不变——此时应修正假设的变量分类而非强造差异。
    返回（和解后的假设副本，被移动的变量名）；和解会清空自变量时放弃和解（真实设计错误）。
    """
    control = dsl.control_arm()
    if control is None or not dsl.treatment_arms() or not hypothesis.independent_variables:
        return hypothesis, []
    diff: set[str] = set()
    for t in dsl.treatment_arms():
        for k in set(control.parameters) | set(t.parameters):
            if control.parameters.get(k) != t.parameters.get(k):
                diff.add(k)
    ivs = list(hypothesis.independent_variables)
    moved: list[str] = []
    for name in list(ivs):
        if name in diff:
            continue
        values = {repr(a.parameters.get(name)) for a in dsl.arms}
        if len(values) <= 1:  # 全臂恒定（含全缺失）
            ivs.remove(name)
            moved.append(name)
    if not moved or not ivs:
        return hypothesis, []
    cvs = list(hypothesis.controlled_variables) + [m for m in moved if m not in hypothesis.controlled_variables]
    reconciled = hypothesis.model_copy(update={"independent_variables": ivs, "controlled_variables": cvs})
    return reconciled, moved


async def generate_valid_design(
    gateway: ModelGateway,
    hypothesis: ResearchHypothesis,
    evidences: list[Evidence],
    *,
    scenario: str = "rl",
    max_revision_rounds: int = 2,
) -> tuple[ExperimentDSL, ResearchHypothesis, list, int]:
    """生成 → 静态预检 → 违规反馈修订的闭环（PI 审批意见回流雏形）。

    返回 (dsl, 实际用于预检的假设（经 _reconcile_ivs 和解）, 最后一轮违规列表, 总轮数)；
    轮数耗尽仍有 error 时违规列表非空，调用方负责阻断。
    """
    from robo_scientist.planner.validator import validate_dsl

    dsl = await generate_design(gateway, hypothesis, evidences, scenario=scenario)
    hyp_used, moved = _reconcile_ivs(dsl, hypothesis)
    violations = validate_dsl(dsl, hypothesis=hyp_used)
    rounds = 1
    for _ in range(max_revision_rounds):
        errors = [x for x in violations if x.severity == "error"]
        if not errors:
            break
        feedback = "\n".join(f"- [{x.code}] {x.message}" for x in errors)
        dsl = await generate_design(
            gateway, hypothesis, evidences, scenario=scenario, extra_instruction=feedback
        )
        hyp_used, moved = _reconcile_ivs(dsl, hypothesis)
        violations = validate_dsl(dsl, hypothesis=hyp_used)
        rounds += 1
    if moved:
        dsl = dsl.model_copy(update={
            "notes": (dsl.notes + f"\n[自变量和解] {moved} 在全部臂间恒定，已按控制变量处理").strip()
        })
    return dsl, hyp_used, violations, rounds
