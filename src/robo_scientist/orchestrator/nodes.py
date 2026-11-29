"""流水线节点（T3 全部为确定性桩节点；后续任务逐个替换为真实实现）。

桩节点产出符合最终 schema 的数据，保证端到端空跑、HITL、断点续跑与前端
协议先打通；真实节点（T4 起）保持相同输入/输出契约即可无缝替换。
"""

from __future__ import annotations

import json
import time
from typing import Any

from langgraph.types import interrupt

from robo_scientist.orchestrator.events import EventBus, EventType
from robo_scientist.orchestrator.state import (
    AnalysisResult,
    Approval,
    DecisionLogEntry,
    Evidence,
    ExperimentRun,
    ExperimentSpec,
    Hypothesis,
    Paper,
    Report,
    ResearchState,
    ReviewVerdict,
)


def _log(node: str, action: str, detail: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "decision_log": [
            DecisionLogEntry(ts=time.time(), node=node, action=action, detail=detail or {})
        ]
    }


#: 环境 id → 人话描述（未登记的环境原样展示，便于后续补充）
_ENV_CN = {
    "CartPole-v1": "小车倒立摆（CartPole）",
    "MiniGrid-DoorKey-5x5-v0": "MiniGrid 找钥匙开门 5×5 网格世界",
    "MiniGrid-DoorKey-6x6-v0": "MiniGrid 找钥匙开门 6×6 网格世界",
    "MiniGrid-Empty-5x5-v0": "MiniGrid 空房间 5×5 网格世界",
    "MiniGrid-Empty-6x6-v0": "MiniGrid 空房间 6×6 网格世界",
    "MiniGrid-MultiRoom-N2-S4-v0": "MiniGrid 多房间 2 房间任务",
}

#: 指标名 → 人话描述
_METRIC_CN = {
    "success_rate": "任务成功率",
    "mean_return": "平均回报（越高越好）",
    "avg_return": "平均回报（越高越好）",
    "eval_return": "评估回报",
    "steps_to_threshold": "达到目标所需的训练步数（越少越省）",
    "episode_length": "每回合步数",
    "loss": "训练损失",
}

#: 实验臂角色 → 人话描述
_ROLE_CN = {
    "control": "对照组（基线做法）",
    "treatment": "实验组（新做法）",
    "ablation": "消融组（去掉某个部件，用来确认它是否真的有用）",
}


#: 常见实验参数 → 人话描述（翻译不了的参数不进正文，避免用户看代码）
_PARAM_CN = {
    "intrinsic_coef": "好奇心奖励系数",
    "curiosity_coef": "好奇心奖励系数",
    "reward_variant": "奖励设计",
    "clip_eps": "策略更新幅度上限",
    "learning_rate": "学习率",
    "lr": "学习率",
    "gamma": "折扣因子",
    "entropy_coef": "探索强度",
    "batch_size": "每批样本数",
    "n_steps": "每次采样步数",
}


def _humanize_params(params: dict[str, Any]) -> str:
    """把能翻译的参数写成中文；翻译不了的（训练步数等技术项）不展示。"""
    parts = []
    for k, v in (params or {}).items():
        if k == "total_timesteps":
            continue
        label = _PARAM_CN.get(k)
        if not label:
            continue
        if isinstance(v, float):
            v = round(v, 4)
        parts.append(f"{label} {v}")
    return "，".join(parts)


def plan_narrative(
    plan: ExperimentSpec,
    *,
    question: str = "",
    hypothesis: str = "",
) -> str:
    """把实验方案翻译成**人能看懂的中文说明**（用于审批卡与实验页，不暴露代码）。"""
    try:
        dsl = json.loads(plan.dsl_json) if plan.dsl_json else {}
    except (ValueError, TypeError):
        dsl = {}
    arms = dsl.get("arms") or []
    seeds = list(plan.seeds or dsl.get("seeds") or [])
    steps = int((plan.budget or {}).get("total_timesteps") or 0)
    for arm in arms:
        steps = max(steps, int((arm.get("parameters") or {}).get("total_timesteps") or 0))
    n_runs = max(1, len(arms) or 1) * max(1, len(seeds))
    minutes = (plan.budget or {}).get("wallclock_minutes")

    env_label = _ENV_CN.get(plan.env_id or "", plan.env_id or "未指定环境")
    lines: list[str] = []
    if question:
        lines.append(f"要回答的问题：{question}")
    if hypothesis:
        lines.append(f"本轮要验证的假设：{hypothesis}")
    lines.append(
        f"实验怎么做：在「{env_label}」里训练 {plan.algorithm or '强化学习'} 智能体，"
        f"分成 {len(arms) or 1} 组做对照比较。"
    )
    for i, arm in enumerate(arms[:8], 1):
        role = _ROLE_CN.get(str(arm.get("role", "")), str(arm.get("role", "")) or "实验组")
        params = _humanize_params(arm.get("parameters") or {})
        lines.append(f"  第 {i} 组「{arm.get('name', f'组{i}')}」：{role}" + (f"，关键设置：{params}" if params else ""))
    lines.append(
        f"跑多少：每组用 {len(seeds)} 个随机种子重复实验，"
        f"合计 {n_runs} 次训练" + (f"，每次 {steps:,} 步" if steps else "") + "。"
        + (f"预计总耗时约 {minutes} 分钟。" if minutes else "")
    )
    metrics = [_METRIC_CN.get(m, m) for m in (plan.metrics or [])]
    if metrics:
        lines.append(f"看什么：{'、'.join(metrics)}。")
    lines.append(
        "怎样算成功：会比较各组的平均表现和波动，并做统计检验，"
        "只有差异足够显著、且在多组随机种子上稳定，才算支持假设；数据不支持就如实写不支持。"
    )
    return "\n".join(lines)


def plan_summary(plan: ExperimentSpec | None, round_no: int = 1) -> dict[str, Any]:
    """把实验方案压成**可读的审批摘要**（不包含 dsl_json 原始串，供 HITL 弹窗直接渲染）。"""
    if plan is None:
        return {"round": round_no}
    arms: list[dict[str, Any]] = []
    power: Any = None
    try:
        dsl = json.loads(plan.dsl_json) if plan.dsl_json else {}
        power = dsl.get("power")
        for arm in dsl.get("arms", [])[:12]:
            arms.append({
                "name": str(arm.get("name", "")),
                "role": str(arm.get("role", "")),
                "parameters": arm.get("parameters", {}),
            })
    except (ValueError, TypeError):
        arms = []
    if not arms:
        arms = [{"name": "default", "role": "control", "parameters": plan.parameters}]
    return {
        "round": round_no,
        "experiment_id": plan.id,
        "name": plan.name,
        "scenario": plan.scenario,
        "env_id": plan.env_id,
        "algorithm": plan.algorithm,
        "arms": arms,
        "n_arms": len(arms),
        "seeds": list(plan.seeds),
        "n_runs": len(arms) * len(plan.seeds),
        "budget": plan.budget,
        "metrics": list(plan.metrics),
        "power": power,
        "narrative": plan.narrative or plan_narrative(plan),
    }


class StubNodes:
    """节点集合（闭包持有事件总线与 HITL 策略）。"""

    def __init__(self, bus: EventBus, *, auto_approve: bool = False) -> None:
        self.bus = bus
        self.auto_approve = auto_approve

    # ------------------------------------------------------------ intake
    async def intake(self, state: ResearchState) -> dict[str, Any]:
        frm = state.get("phase", "start")
        self.bus.phase(frm, "intake", "解析研究问题与场景边界")
        meta = state["meta"]
        self.bus.emit(
            EventType.AGENT_MESSAGE,
            phase="intake",
            message=f"研究问题：{meta.question}（场景：{meta.scenario}）",
        )
        return {"phase": "intake", "error": None, **_log("intake", "question-parsed")}

    # ------------------------------------------------------------ search
    async def search(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("intake", "search", "检索相关文献（桩：预置经典文献）")
        papers = [
            Paper(
                id="schulman2017ppo",
                title="Proximal Policy Optimization Algorithms",
                authors=["John Schulman", "Filip Wolski", "Prafulla Dhariwal"],
                year=2017,
                source="arxiv",
                abstract="PPO 通过裁剪代理目标实现单调改进的策略优化。",
                url="https://arxiv.org/abs/1707.06347",
                is_stub=True,
            ),
            Paper(
                id="chevalier2018minigrid",
                title="MiniGrid and MiniGrid Behaviour Suite for Reinforcement Learning",
                authors=["Maxime Chevalier-Boisvert", "Lucas Willems", "Salma Roussi"],
                year=2018,
                source="arxiv",
                abstract="轻量网格世界基准，适合稀疏奖励与探索研究的快速迭代。",
                url="https://arxiv.org/abs/1806.08889",
                is_stub=True,
            ),
        ]
        self.bus.emit(
            EventType.TOOL_RESULT, phase="search", message=f"检索到 {len(papers)} 篇文献（桩）"
        )
        return {"phase": "search", "papers": papers, **_log("search", "papers-found", {"n": 2})}

    # ------------------------------------------------------------ read
    async def read(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("search", "read", "精读文献并抽取证据（桩）")
        evidences = [
            Evidence(
                id="ev1",
                paper_id="schulman2017ppo",
                claim="裁剪比值 epsilon=0.2 在多数任务上兼顾稳定性与性能",
                quote="epsilon=0.2 ...",
                kind="method",
                page=3,
                is_stub=True,
            ),
            Evidence(
                id="ev2",
                paper_id="chevalier2018minigrid",
                claim="MiniGrid 稀疏奖励设定下探索策略差异显著，适合检验样本效率",
                quote="...",
                kind="text",
                page=2,
                is_stub=True,
            ),
        ]
        return {"phase": "read", "evidences": evidences, **_log("read", "evidence-extracted")}

    # ------------------------------------------------------------ hypothesize
    async def hypothesize(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("read", "hypothesize", "生成可证伪假设（桩）")
        h = Hypothesis(
            id="H1",
            statement=(
                "在 MiniGrid-DoorKey-5x5 稀疏奖励任务上，PPO 引入基于计数的内在奖励后，"
                "达到 0.9 成功率所需环境步数较基线减少 ≥30%。"
            ),
            rationale="证据 ev2 表明该环境对探索敏感；内在奖励直接缓解稀疏奖励探索难题。",
            variables={"intrinsic_coef": 0.01, "epsilon": 0.2, "lr": 2.5e-4},
            expected_effect="样本效率提升 ≥30%，最终成功率不低于基线",
            is_stub=True,
        )
        self.bus.emit(EventType.AGENT_MESSAGE, phase="hypothesize", message=h.statement)
        return {
            "phase": "hypothesize",
            "hypotheses": [h],
            **_log("hypothesize", "hypothesis-created", {"id": h.id}),
        }

    # ------------------------------------------------------------ plan
    async def plan(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("hypothesize", "plan", "设计实验方案 DSL（桩）")
        revision = state.get("revision_count", 0)
        spec = ExperimentSpec(
            id="EXP-1",
            name="intrinsic-reward-minigrid-doorkey",
            scenario="rl",
            env_id="MiniGrid-DoorKey-5x5-v0",
            algorithm="PPO",
            parameters={"intrinsic_coef": 0.01, "clip_eps": 0.2, "lr": 2.5e-4},
            seeds=[0, 1, 2],
            budget={"total_timesteps": 100_000, "wallclock_minutes": 20},
            metrics=["success_rate", "mean_return", "steps_to_threshold"],
            revision=revision,
            is_stub=True,
        )
        spec = spec.model_copy(update={
            "narrative": plan_narrative(
                spec,
                question=state["meta"].question,
                hypothesis=(state.get("hypotheses") or [None])[-1].statement
                if state.get("hypotheses")
                else "",
            )
        })
        self.bus.emit(
            EventType.AGENT_MESSAGE,
            phase="plan",
            message=f"方案 rev{revision}：{spec.algorithm} @ {spec.env_id}，"
            f"{len(spec.seeds)} 个种子，预算 {spec.budget}",
            data={"plan": spec.model_dump()},
        )
        return {
            "phase": "plan",
            "plan": spec,
            "revision_count": revision + 1,
            **_log("plan", "plan-drafted", {"revision": revision}),
        }

    # ------------------------------------------------------------ approve (HITL)
    async def approve(self, state: ResearchState) -> dict[str, Any]:
        plan = state["plan"]
        if self.auto_approve:
            self.bus.phase("plan", "approve", "自动放行（--auto-approve）")
            approval = Approval(decision="approve", reason="auto-approve", reviewer="system")
            self.bus.emit(
                EventType.APPROVAL_RESULT,
                phase="approve",
                message="实验方案已自动批准",
                data={"decision": "approve"},
            )
            return {
                "phase": "approve",
                "approval": approval,
                **_log("approve", "auto-approved"),
            }

        # plan 节点已把本轮写入 revision_count（首轮=1），审批轮次直接取该值
        round_no = max(1, int(state.get("revision_count", 0)))
        prev = state.get("approval")
        # 复用上轮授权：用户勾选「后续修订自动放行」后，审稿驳回产生的修订方案不再打断
        if (
            prev is not None
            and prev.decision == "approve"
            and prev.apply_to_revisions
            and not self.auto_approve
        ):
            approval = Approval(
                decision="approve",
                reason=f"沿用上轮授权：修订方案自动放行（第 {round_no} 轮）",
                reviewer="human",
                apply_to_revisions=True,
            )
            self.bus.emit(
                EventType.APPROVAL_RESULT,
                phase="approve",
                message=f"修订方案自动放行（第 {round_no} 轮，沿用上轮授权）",
                data={"decision": "approve", "round": round_no, "auto": True},
            )
            return {
                "phase": "approve",
                "approval": approval,
                **_log("approve", "reused-approval", {"round": round_no}),
            }

        summary = plan_summary(plan, round_no)
        self.bus.emit(
            EventType.APPROVAL_REQUEST,
            phase="approve",
            message=f"实验方案待人工审批（第 {round_no} 轮）",
            data={"plan": summary, "round": round_no},
        )
        # ---- HITL 中断点：resume 时 payload 为审批决定 ----
        payload = interrupt(
            {
                "type": "approval_request",
                "round": round_no,
                "plan": summary,
                "instruction": (
                    "请审批实验方案：decision=approve 通过 / reject 驳回并修订；"
                    "可选 apply_to_revisions=true 表示后续修订方案自动放行"
                ),
            }
        )
        approval = Approval.model_validate(payload)
        self.bus.emit(
            EventType.APPROVAL_RESULT,
            phase="approve",
            message=f"人工决定：{approval.decision}（{approval.reason}）",
            data={"decision": approval.decision, "reason": approval.reason,
                  "apply_to_revisions": approval.apply_to_revisions},
        )
        return {
            "phase": "approve",
            "approval": approval,
            **_log("approve", f"human-{approval.decision}"),
        }

    # ------------------------------------------------------------ execute
    async def execute(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("approve", "execute", "运行实验（桩：确定性伪结果）")
        plan = state["plan"]
        runs: list[ExperimentRun] = []
        for i, seed in enumerate(plan.seeds if plan else [0, 1, 2]):
            run = ExperimentRun(
                id=f"{plan.id if plan else 'EXP'}-s{seed}",
                spec_id=plan.id if plan else "EXP-1",
                seed=seed,
                status="success",
                metrics={
                    "success_rate": 0.92 + 0.01 * i,
                    "mean_return": 0.88 + 0.01 * i,
                    "steps_to_threshold": 52_000 - 2_000 * i,
                },
                artifacts=[
                    f"runs/{plan.id if plan else 'EXP-1'}/seed{seed}/metrics.json",
                    f"runs/{plan.id if plan else 'EXP-1'}/seed{seed}/curves.csv",
                ],
                logs="stub run complete",
                is_stub=True,
            )
            runs.append(run)
            self.bus.emit(
                EventType.RUN_METRIC,
                phase="execute",
                message=f"seed={seed} 完成：success_rate={run.metrics['success_rate']:.2f}",
                data={"run": run.model_dump()},
            )
        return {
            "phase": "execute",
            "runs": runs,
            **_log("execute", "runs-complete", {"n": len(runs)}),
        }

    # ------------------------------------------------------------ analyze
    async def analyze(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("execute", "analyze", "统计分析与假设检验（桩）")
        result = AnalysisResult(
            hypothesis_id="H1",
            supported=True,
            effect_summary="内在奖励组平均 50k 步达到阈值，较基线 78k 步减少 35.9%（桩）",
            statistical_tests=[
                {"name": "mannwhitneyu", "statistic": 0.0, "p_value": 0.046},
                {"name": "cohend", "value": 1.42},
            ],
            figures=["figures/success_rate_curves.png"],
            is_stub=True,
        )
        return {
            "phase": "analyze",
            "analyses": [result],
            **_log("analyze", "analysis-complete", {"supported": True}),
        }

    # ------------------------------------------------------------ review
    async def review(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("analyze", "review", "模拟审稿人审查（桩：直接通过）")
        verdict = ReviewVerdict(
            round=len(state.get("reviews", [])) + 1,
            decision="approve",
            comments="证据链完整、统计显著，可进入写作（桩）。",
            is_stub=True,
        )
        return {
            "phase": "review",
            "reviews": [verdict],
            **_log("review", "verdict", {"decision": verdict.decision}),
        }

    # ------------------------------------------------------------ write
    async def write(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("review", "write", "撰写报告并绑定证据链（桩）")
        h = state["hypotheses"][-1]
        a = state["analyses"][-1]
        report = Report(
            markdown=(
                f"# 实验报告（桩）\n\n## 假设\n{h.statement}\n\n"
                f"## 结论\n{'支持' if a.supported else '不支持'}该假设。{a.effect_summary}\n"
            ),
            claims=[
                {
                    "claim": h.statement,
                    "evidence_ids": ["ev1", "ev2"],
                    "analysis_id": "H1",
                }
            ],
            references=[p.id for p in state.get("papers", [])],
            artifact_paths=["figures/success_rate_curves.png"],
            is_stub=True,
        )
        return {"phase": "write", "report": report, **_log("write", "report-drafted")}

    # ------------------------------------------------------------ archive
    async def archive(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("write", "archive", "归档研究产物（桩）")
        self.bus.emit(
            EventType.AGENT_MESSAGE,
            phase="archive",
            message="研究闭环完成：假设—实验—验证—迭代",
        )
        return {"phase": "completed", **_log("archive", "archived")}

    def as_dict(self) -> dict[str, Any]:
        return {
            "intake": self.intake,
            "search": self.search,
            "read": self.read,
            "hypothesize": self.hypothesize,
            "plan": self.plan,
            "approve": self.approve,
            "execute": self.execute,
            "analyze": self.analyze,
            "review": self.review,
            "write": self.write,
            "archive": self.archive,
        }
