"""假设生成器（FR-13）：基于文献证据生成 ≥3 条可证伪候选假设，供 PI 排序裁决。

与精读锚点同一原则：假设引用的 evidence_id 必须真实存在，幻觉引用直接剔除。
"""

from __future__ import annotations

import json
from typing import Any

from robo_scientist.figure_pipeline.extract import loads_lenient_json
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.gateway.models import ModelRole
from robo_scientist.orchestrator.state import Evidence
from robo_scientist.planner.schemas import ResearchHypothesis
from robo_scientist.planner.validator import validate_hypothesis

HYPOTHESIS_SYSTEM_PROMPT = """你是首席科学家（PI）。基于研究问题与已精读文献的证据清单，提出至少 3 条相互竞争、可证伪的候选假设。
每条假设必须：
1. statement（H1，备择假设）：具体、可量化检验，包含任务/环境与预期效应方向和幅度；
2. null_hypothesis（H0）：与 H1 对立的零假设（通常为"无效应/无差异"）；
3. independent_variables：将被实验操纵的自变量参数名（与超参命名一致，如 clip_eps、intrinsic_coef）——仅列入
   将在臂间取【不同值】的参数；若某变量在所有组中保持同一取值（如 kl_coef=0 对标准 PPO 与去裁剪变体都成立），
   列入 controlled_variables 而非 independent_variables；
4. dependent_variables：被观测的因变量指标名（如 mean_return、steps_to_threshold、success_rate）；
5. controlled_variables：必须在组间保持一致的控制变量；
6. expected_effect：预期效应方向与最小可检测幅度；
7. falsification_criteria：明确的可证伪判据——出现什么统计结果就拒绝 H1（含检验方法与阈值）；
8. evidence_ids：支撑该假设的证据 id，只能取自证据清单中真实存在的 id，至少 1 条；
9. rationale：证据如何导向该假设的推理链；
10. priority：1-10 的研究价值/可行性综合分（效应大、可在预算内验证、证据强者高分）。
鼓励提出方向不同甚至相互对立的假设（如「超参不敏感」vs「存在最优区间」），不要只给同一结论的改写。
严格只输出 JSON，第一个字符必须是 {。JSON 字符串值内严禁出现英文半角双引号，引用/强调一律用中文「」；字符串内不得有裸换行。
{"hypotheses": [{"id": "H1", "statement": "...", "null_hypothesis": "...", "independent_variables": ["..."],
  "dependent_variables": ["..."], "controlled_variables": ["..."], "expected_effect": "...",
  "falsification_criteria": "...", "evidence_ids": ["..."], "rationale": "...", "priority": 8}, ...]}"""


def render_evidence_context(evidences: list[Evidence]) -> str:
    lines = []
    for e in evidences:
        loc = f"p{e.page}" if e.page is not None else "p?"
        if e.figure_ref:
            loc += f"/{e.figure_ref}"
        lines.append(f"- [{e.id}] ({e.paper_id}, {loc}, {e.kind}) {e.claim}")
    return "\n".join(lines)


def parse_hypotheses_json(text: str) -> list[dict[str, Any]]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"未找到 JSON: {text[:200]}")
    body = text[start : end + 1]
    payload = loads_lenient_json(body)
    return payload.get("hypotheses", [])


async def generate_hypotheses(
    gateway: ModelGateway,
    question: str,
    evidences: list[Evidence],
    *,
    scenario: str = "rl",
    n: int = 3,
) -> tuple[list[ResearchHypothesis], list[str]]:
    """生成候选假设。返回（有效假设列表，丢弃原因列表）。

    过滤规则：schema 不合法、证据 id 不存在（幻觉引用）、有 error 级预检违规者丢弃。
    """
    evidence_block = render_evidence_context(evidences) or "（无证据——不得编造 evidence_id）"
    prompt = (
        f"研究问题：{question}\n场景：{scenario}\n\n"
        f"证据清单：\n{evidence_block}\n\n"
        f"请提出至少 {n} 条候选假设。\n\n{HYPOTHESIS_SYSTEM_PROMPT}"
    )
    resp = await gateway.chat(
        [{"role": "user", "content": prompt}],
        role=ModelRole.PLANNER,
        temperature=0.5,
        max_tokens=4096,
        thinking=False,
        purpose="hypothesis-gen",
    )
    try:
        raw = parse_hypotheses_json(resp.content)
    except (ValueError, json.JSONDecodeError):
        resp = await gateway.chat(
            [{"role": "user", "content": prompt + "\n\n再次强调：直接输出 JSON，第一个字符必须是 {，禁止思考过程。"}],
            role=ModelRole.PLANNER,
            temperature=0.5,
            max_tokens=4096,
            thinking=False,
            use_cache=False,
            purpose="hypothesis-gen-retry",
        )
        raw = parse_hypotheses_json(resp.content)

    known = {e.id for e in evidences}
    valid: list[ResearchHypothesis] = []
    dropped: list[str] = []
    for i, item in enumerate(raw, start=1):
        try:
            h = ResearchHypothesis(**item)
        except Exception as exc:  # noqa: BLE001
            first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            dropped.append(f"#{i} schema 非法：{first}")
            continue
        if not h.id:
            h = h.model_copy(update={"id": f"H{len(valid) + 1}"})
        violations = validate_hypothesis(h, known)
        errors = [x for x in violations if x.severity == "error"]
        if errors:
            dropped.append(f"{h.id}：" + "；".join(x.message for x in errors))
            continue
        valid.append(h)
    valid.sort(key=lambda x: x.priority, reverse=True)
    return valid, dropped
