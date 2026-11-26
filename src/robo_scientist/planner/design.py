"""实验方案规划器（FR-14）：选中假设 → 可执行实验 DSL；静态预检由调用方执行。"""

from __future__ import annotations

import json
import re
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
   参数键一律用英文 snake_case（如 clip_eps / learning_rate / control_strategy / ent_coef）；假设里的自变量若是中文概念名
   （如「控制策略」「裁剪系数」），请用能一一对应的英文参数键来实现，每个自变量只对应一个键，不要额外制造差异参数。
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

    dsl = _enforce_power_consistency(ExperimentDSL(**payload))
    dsl, env_notes = normalize_env(dsl)
    if env_notes:
        dsl = dsl.model_copy(update={
            "notes": (dsl.notes + "\n[环境白名单兜底] " + "；".join(env_notes)).strip()
        })
    return dsl


def normalize_env(dsl: ExperimentDSL) -> tuple[ExperimentDSL, list[str]]:
    """把 env_id / algorithm 兜底到本机可执行的白名单（否则执行阶段必然全 run 失败）。

    模型会为不熟悉的领域凭空造环境 id（如 SBAR-WPT-Overshoot-v0），静态预检只查非空，
    直到真在 runner 里 gym.make 才炸。这里在方案阶段就纠正并留痕。
    """
    if dsl.scenario != "rl":
        return dsl, []
    try:
        from robo_scientist.repair.patcher import env_candidates
    except Exception:  # noqa: BLE001 - 拿不到白名单就不动（不阻断规划）
        return dsl, []
    candidates = list(env_candidates())
    if not candidates:
        return dsl, []
    notes: list[str] = []
    updates: dict[str, Any] = {}
    algorithm = dsl.algorithm.strip().upper()
    if algorithm not in _ALGO_FALLBACK:
        updates["algorithm"] = "PPO"
        notes.append(f"算法 {dsl.algorithm} 不在可执行白名单，改为 PPO")
    if dsl.env_id.strip() not in candidates:
        target = "CartPole-v1" if "CartPole-v1" in candidates else candidates[0]
        updates["env_id"] = target
        notes.append(f"环境 {dsl.env_id} 不在可执行白名单，改为 {target}")
    if not updates:
        return dsl, []
    return dsl.model_copy(update=updates), notes


_ALGO_FALLBACK = ("PPO", "A2C", "DQN")


def _enforce_power_consistency(dsl: ExperimentDSL) -> ExperimentDSL:
    """功效与重复数相关字段的服务端权威兜底。

    模型算术不可信：suggested_repeats 按公式重算；种子去重、空种子补齐、
    n_repeats 与种子数对齐（D013/D014/D012）、重复数不足功效要求时扩种子（D016）；
    max_runs 与 臂数×种子数 对齐。改动留痕于 notes。
    """
    notes: list[str] = []
    # —— 种子：去重（保序）、补齐到 target 个 ——
    seeds: list[int] = []
    for s in dsl.seeds:
        if s not in seeds:
            seeds.append(int(s))
    if len(seeds) != len(dsl.seeds):
        notes.append(f"种子去重 {list(dsl.seeds)} → {seeds}")

    pc = dsl.power
    need = 0
    if pc.min_effect_size > 0 and 0 < pc.alpha < 1 and 0 < pc.power < 1:
        need = suggested_repeats(pc.min_effect_size, pc.alpha, pc.power)
        if pc.suggested_repeats != need:
            dsl = dsl.model_copy(update={"power": pc.model_copy(update={"suggested_repeats": need})})
            notes.append(f"suggested_repeats 按功效公式重算为 {need}")

    # 目标重复数取三者最大：已有种子、模型声明的 n_repeats（上限 40 防跑飞）、功效要求（下限 3）
    planned = dsl.n_repeats if 0 < dsl.n_repeats <= 40 else 0
    target = max(len(seeds), planned, need, 3)
    if len(seeds) < target:
        start = max(seeds) + 1 if seeds else 0
        seeds = seeds + list(range(start, start + (target - len(seeds))))
        notes.append(f"种子补齐至 {target} 个（原 {len(dsl.seeds)} 个）")
    if dsl.n_repeats != len(seeds) or list(dsl.seeds) != seeds:
        if dsl.n_repeats != len(seeds):
            notes.append(f"n_repeats 由 {dsl.n_repeats} 对齐为种子数 {len(seeds)}")
        dsl = dsl.model_copy(update={"n_repeats": len(seeds), "seeds": seeds})

    total_runs = len(dsl.arms) * dsl.n_repeats
    if dsl.budget.max_runs > 0 and total_runs > dsl.budget.max_runs:
        dsl = dsl.model_copy(update={"budget": dsl.budget.model_copy(update={"max_runs": total_runs})})
        notes.append(f"max_runs 上调至 {total_runs}（臂数×种子数）")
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


# 参数键分词 → 中英文线索：用于把假设里自由表述的自变量（多为中文概念名，
# 如「控制策略（无控制器 vs 斜坡型参考）」）对齐到 DSL 里的英文参数键（control_strategy）。
_TOKEN_HINTS: dict[str, tuple[str, ...]] = {
    "control": ("控制",),
    "controller": ("控制", "控制器"),
    "strategy": ("策略", "方法", "方案"),
    "policy": ("策略",),
    "clip": ("裁剪", "截断"),
    "eps": ("阈值", "系数", "范围", "幅度"),
    "learning": ("学习",),
    "rate": ("率",),
    "lr": ("学习率", "步长"),
    "gamma": ("折扣",),
    "discount": ("折扣",),
    "entropy": ("熵",),
    "ent": ("熵",),
    "coef": ("系数", "权重"),
    "batch": ("批量",),
    "size": ("大小", "规模", "数量"),
    "step": ("步",),
    "steps": ("步",),
    "timesteps": ("步数", "训练步"),
    "reward": ("奖励",),
    "network": ("网络",),
    "hidden": ("隐层", "网络", "层"),
    "layer": ("层",),
    "activation": ("激活",),
    "optimizer": ("优化器",),
    "advantage": ("优势",),
    "gae": ("优势",),
    "lambda": ("系数", "衰减"),
    "noise": ("噪声",),
    "temperature": ("温度",),
    "exploration": ("探索",),
    "damping": ("阻尼",),
    "voltage": ("电压",),
    "current": ("电流",),
    "frequency": ("频率",),
    "resonance": ("谐振",),
    "load": ("负载",),
    "filter": ("滤波",),
    "inverse": ("逆模型", "逆"),
}


def _norm_key(name: str) -> str:
    """参数键/变量名的比较用归一化：忽略大小写与分隔符。"""
    return re.sub(r"[^0-9a-z]+", "", name.lower())


def _key_hint_score(key: str, declared_text: str) -> int:
    """参数键与「假设自变量文字」的语义线索分（词根命中数）。"""
    score = 0
    for token in (t for t in re.split(r"[^0-9a-zA-Z]+", key.lower()) if t):
        if len(token) >= 3 and token in declared_text:
            score += 2
        score += sum(1 for zh in _TOKEN_HINTS.get(token, ()) if zh in declared_text)
    return score


def _match_declared(declared: list[str], diff: set[str]) -> tuple[list[str], list[str]]:
    """把声明名与臂间差异键做精确匹配（忽略大小写/分隔符）。

    返回（命中并归一为 DSL 键名的声明, 未被任何声明命中的差异键）。
    """
    by_norm = {_norm_key(k): k for k in diff}
    matched: list[str] = []
    for name in declared:
        key = by_norm.get(_norm_key(name))
        if key is not None and key not in matched:
            matched.append(key)
    return matched, sorted(diff - set(matched))


def _align_ivs(
    dsl: ExperimentDSL, hypothesis: ResearchHypothesis
) -> tuple[ExperimentDSL, ResearchHypothesis, list[str]]:
    """D010 的确定性修复：把假设的自变量对齐到臂间真实差异，并清掉未声明的混淆差异。

    假设的自变量常是自由表述（中文概念名），DSL 臂参数是英文键，二者不同名时校验必然
    报 D010+D011。修复策略（确定性、可按 notes 追溯）：
    1) 同名命中：声明名与差异键精确对应 → 直接认作已操作化；
    2) 语义命中：一个都没对上时，按语义线索给差异键打分，取前 N 个（N=声明个数）作为
       该概念的操作化键，原概念名移入控制变量；
    3) 剩余差异键：对照组与处理组都有的键 → 一律固定为对照值（消除混淆）；
       只有处理组有的键（结构性差异）→ 补声明为自变量。
    """
    control = dsl.control_arm()
    treatments = dsl.treatment_arms()
    if control is None or not treatments or not hypothesis.independent_variables:
        return dsl, hypothesis, []
    diff: set[str] = set()
    for t in treatments:
        for k in set(control.parameters) | set(t.parameters):
            if control.parameters.get(k) != t.parameters.get(k):
                diff.add(k)
    if not diff:
        return dsl, hypothesis, []

    declared = [d for d in hypothesis.independent_variables if d.strip()]
    matched, leftover = _match_declared(declared, diff)
    ivs = list(matched)
    concept_moved: list[str] = []
    if not matched and leftover:
        text = " ".join(declared).lower()
        ranked = sorted(leftover, key=lambda k: (-_key_hint_score(k, text), k))
        take = sorted(ranked[: max(1, len(declared))])
        ivs = take
        leftover = [k for k in leftover if k not in take]
        concept_moved = [d for d in declared if d not in take]

    unify: list[str] = []
    added: list[str] = []
    for k in leftover:
        if k in control.parameters and all(k in t.parameters for t in treatments):
            unify.append(k)
        else:
            added.append(k)
    if unify:
        arms = []
        for arm in dsl.arms:
            if arm.role != "treatment":
                arms.append(arm)
                continue
            params = dict(arm.parameters)
            for k in unify:
                params[k] = control.parameters[k]
            arms.append(arm.model_copy(update={"parameters": params}))
        dsl = dsl.model_copy(update={"arms": arms})

    new_ivs = list(ivs) + [k for k in added if k not in ivs]
    new_cvs = [c for c in hypothesis.controlled_variables if c not in new_ivs]
    for c in concept_moved:
        if c not in new_cvs:
            new_cvs.append(c)
    if new_ivs != list(hypothesis.independent_variables) or new_cvs != list(hypothesis.controlled_variables):
        hypothesis = hypothesis.model_copy(
            update={"independent_variables": new_ivs, "controlled_variables": new_cvs}
        )

    notes: list[str] = []
    if concept_moved:
        notes.append(f"自变量按参数键对齐：{'、'.join(concept_moved)} → {ivs}")
    if unify:
        notes.append(f"未声明的臂间差异已固定为对照值：{unify}")
    if added:
        notes.append(f"补声明为自变量：{added}")
    return dsl, hypothesis, notes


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

    align_notes: list[str] = []

    def _prepare(dsl_in: ExperimentDSL) -> tuple[ExperimentDSL, ResearchHypothesis, list[str]]:
        """确定性修复：先对齐自变量（D010），再和解恒定自变量（D011）。"""
        dsl_out, hyp_aligned, notes = _align_ivs(dsl_in, hypothesis)
        hyp_out, moved = _reconcile_ivs(dsl_out, hyp_aligned)
        if moved:
            notes = notes + [f"{moved} 在全部臂间恒定，已按控制变量处理"]
        return dsl_out, hyp_out, notes

    dsl = await generate_design(gateway, hypothesis, evidences, scenario=scenario)
    dsl, hyp_used, align_notes = _prepare(dsl)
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
        dsl, hyp_used, align_notes = _prepare(dsl)
        violations = validate_dsl(dsl, hypothesis=hyp_used)
        rounds += 1
    if align_notes:
        dsl = dsl.model_copy(update={
            "notes": (dsl.notes + "\n[自变量对齐] " + "；".join(align_notes)).strip()
        })
    return dsl, hyp_used, violations, rounds
