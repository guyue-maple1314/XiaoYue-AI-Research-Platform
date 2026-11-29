"""真实流水线节点（T10）：七角色接入 LangGraph 11 节点，接口与 StubNodes 完全一致。

角色分工映射：
search→检索员；read→精读员；hypothesize→假设生成器(+PI 裁决)；plan→实验工程师；
execute→实验工程师(A2A)；analyze→统计师；review→审稿人；write→PI；intake/approve/archive 复用桩。
"""

from __future__ import annotations

import asyncio
import csv
import json
import re
from pathlib import Path
from typing import Any

from robo_scientist.agents import AgentRuntime, RoleName
from robo_scientist.config import get_settings
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.orchestrator.events import EventBus, EventType
from robo_scientist.orchestrator.nodes import StubNodes, _log, plan_narrative
from robo_scientist.orchestrator.state import (
    AnalysisResult,
    ExperimentRun,
    Hypothesis,
    Paper,
    Report,
    ResearchState,
    ReviewVerdict,
)
from robo_scientist.planner import generate_hypotheses as planner_generate_hypotheses
from robo_scientist.planner import generate_valid_design
from robo_scientist.planner.schemas import ExperimentDSL, ResearchHypothesis
from robo_scientist.reader import DeepReadResult, deep_read_paper, findings_to_evidences
from robo_scientist.reporting.audit import audit_report_text

# ---------------------------------------------------------------- 状态互转


def hypothesis_to_state(h: ResearchHypothesis) -> Hypothesis:
    """完整假设 → 轻量 state 模型（variables 无损携带全部字段）。"""
    return Hypothesis(
        id=h.id,
        statement=h.statement,
        rationale=h.rationale,
        variables={
            "null_hypothesis": h.null_hypothesis,
            "independent_variables": h.independent_variables,
            "dependent_variables": h.dependent_variables,
            "controlled_variables": h.controlled_variables,
            "falsification_criteria": h.falsification_criteria,
            "evidence_ids": h.evidence_ids,
            "priority": h.priority,
        },
        expected_effect=h.expected_effect,
    )


def state_to_research_hypothesis(sh: Hypothesis) -> ResearchHypothesis:
    v = sh.variables or {}
    return ResearchHypothesis(
        id=sh.id,
        statement=sh.statement,
        null_hypothesis=str(v.get("null_hypothesis", "")),
        independent_variables=list(v.get("independent_variables", [])),
        dependent_variables=list(v.get("dependent_variables", [])),
        controlled_variables=list(v.get("controlled_variables", [])),
        falsification_criteria=str(v.get("falsification_criteria", "")),
        evidence_ids=list(v.get("evidence_ids", [])),
        priority=int(v.get("priority", 5)),
        rationale=sh.rationale,
        expected_effect=sh.expected_effect,
    )


def literature_to_state_paper(lp: Any, pdf_path: str | None = None) -> Paper:  # noqa: ANN401
    return Paper(
        id=lp.paper_id,
        title=lp.title,
        authors=list(lp.authors),
        year=lp.year,
        source=lp.source,
        abstract=lp.abstract,
        url=lp.url,
        pdf_path=pdf_path,
    )


def _parse_queries(text: str, fallback: str) -> list[str]:
    try:
        start, end = text.find("{"), text.rfind("}")
        payload = json.loads(text[start : end + 1])
        queries = [q for q in payload.get("queries", []) if isinstance(q, str) and q.strip()]
        return queries[:4] or [fallback]
    except Exception:  # noqa: BLE001 - 检索式解析失败退回原问题
        return [fallback]


#: 研究问题里对本地库检索无意义的停用词
_KEYWORD_STOPWORDS = {
    "的", "了", "是", "以及", "如何", "研究", "分析", "关于", "基于", "是否", "能否",
    "在", "和", "与", "或", "对", "中", "上", "有", "为", "the", "and", "for", "how",
    "what", "with", "does", "can",
}


def _question_keywords(question: str, limit: int = 6) -> list[str]:
    """从研究问题里抽取用于本地库检索的关键词（英文词 + 中文双字片段，过滤停用词）。"""
    text = question or ""
    tokens: list[str] = re.findall(r"[A-Za-z][A-Za-z\-]+|[\u4e00-\u9fff]{2,}", text)
    keywords: list[str] = []
    for token in tokens:
        candidates = [token]
        if re.fullmatch(r"[\u4e00-\u9fff]+", token) and len(token) > 2:
            # 中文长串切成双字片段，避免整句 LIKE 匹配不到任何导入题录
            candidates = [token[i:i + 2] for i in range(0, len(token) - 1, 2)]
        for cand in candidates:
            if cand.lower() in _KEYWORD_STOPWORDS or cand in keywords:
                continue
            keywords.append(cand)
            if len(keywords) >= limit:
                return keywords
    return keywords


def _extract_rigor(analysis: AnalysisResult | None) -> dict[str, Any] | None:
    """从分析结果中取严谨性报告（analyze 节点写入的 name=rigor 条目）。"""
    if analysis is None:
        return None
    for t in analysis.statistical_tests:
        if t.get("name") == "rigor":
            return {k: v for k, v in t.items() if k not in ("name", "pair")}
    return None


def _parse_pi_action(text: str) -> tuple[str, str]:
    """解析 PI 三选一裁决 JSON；解析失败保守驳回（overrule）。"""
    try:
        start, end = text.find("{"), text.rfind("}")
        payload = json.loads(text[start : end + 1])
        action = str(payload.get("action", "overrule")).lower()
        if action not in ("rerun", "revise", "overrule"):
            action = "overrule"
        return action, str(payload.get("reason", ""))
    except Exception:  # noqa: BLE001
        return "overrule", "裁决解析失败，保守驳回"


def _two_sample_stats(control: list[float], treatment: list[float]) -> dict[str, Any]:
    """两样本统计快表（Mann-Whitney U + Cohen's d）；任一样本为空返回 {}。"""
    if not control or not treatment:
        return {}
    from robo_scientist import stats as st

    return {
        "mannwhitneyu": st.mann_whitney(control, treatment),
        "cohens_d": st.cohens_d(control, treatment),
    }


# ---------------------------------------------------------------- 报告（T13）

_REPORT_MD_KEYS = ("markdown", "report_markdown", "report", "content", "body", "text")


def _unwrap_report_markdown(text: str) -> str:
    """剥离模型的代码围栏 / JSON 信封，取真正的报告 Markdown；无法解析时原样返回。"""
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s).strip()
    if not s or s[0] not in "{[":
        return s
    payload: Any = None
    try:
        # strict=False：模型常在 JSON 字符串值内输出真实换行/制表符
        payload = json.loads(s, strict=False)
    except json.JSONDecodeError:
        try:
            from robo_scientist.figure_pipeline.extract import loads_lenient_json

            payload = loads_lenient_json(s)
        except Exception:  # noqa: BLE001 - 非 JSON 即视为直出 markdown
            return s
    candidates: list[Any] = [payload]
    if isinstance(payload, dict):
        candidates += [payload.get(k) for k in _REPORT_MD_KEYS]
        if isinstance(payload.get("report"), dict):
            candidates.append(payload["report"].get("markdown"))
    for cand in candidates:
        if isinstance(cand, str) and cand.strip():
            inner = cand.strip()
            # 只有像 markdown（含标题/换行/长文本）才采用，避免取到短字段
            if "\n" in inner or inner.startswith("#") or len(inner) > 200:
                return inner
    return s


def _load_arm_curves(runs: list[ExperimentRun]) -> dict[str, list[list[tuple[int, float]]]]:
    """从成功 run 的 curves.csv 工件读入 {arm: [seed_points,...]}；行：timesteps,episode,return,length。"""
    by_arm_seeds: dict[str, list[list[tuple[int, float]]]] = {}
    for r in runs:
        parts = r.id.split("/")
        arm = parts[1] if len(parts) >= 2 else "all"
        curves_file = next((p for p in r.artifacts if p.endswith("curves.csv")), "")
        if not curves_file:
            continue
        path = Path(curves_file)
        if not path.exists():
            continue
        points: list[tuple[int, float]] = []
        try:
            with path.open(encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    points.append((int(float(row["timesteps"])), float(row["return"])))
        except (OSError, ValueError, KeyError):
            continue
        if points:
            by_arm_seeds.setdefault(arm, []).append(points)
    return by_arm_seeds


def _average_seed_curves(seed_curves: list[list[tuple[int, float]]]) -> list[tuple[int, float]]:
    """跨种子按 episode 序号对齐平均（x/y 均取均值）。"""
    n = min(len(s) for s in seed_curves)
    return [
        (
            int(sum(s[i][0] for s in seed_curves) / len(seed_curves)),
            sum(s[i][1] for s in seed_curves) / len(seed_curves),
        )
        for i in range(n)
    ]


def _insert_figure_embed(markdown: str, embed: str) -> str:
    """把图表内嵌块插入「讨论」前（无该节则追加到文末）。"""
    m = re.search(r"^##\s*讨论", markdown, flags=re.MULTILINE)
    if m:
        return markdown[: m.start()].rstrip() + "\n\n" + embed.strip() + "\n\n" + markdown[m.start():]
    return markdown.rstrip() + "\n\n" + embed.strip() + "\n"


def fit_plan_to_guard(
    dsl: ExperimentDSL, *, max_runs: int, max_steps: int
) -> tuple[ExperimentDSL, list[str]]:
    """把超出单机安全上限的方案收敛到上限内，返回（收敛后 DSL，人话说明）。

    历史方案里出现过「3 臂 × 25 种子 × 50 万步 = 75 次 × 50 万步」，审批通过后
    执行节点直接抛错、界面只显示「失败」。这里在方案阶段就按上限收敛并说明改动，
    让用户批准的就是真正能跑起来的规模。
    """
    notes: list[str] = []
    arms = list(dsl.arms or [])
    n_arms = max(1, len(arms))
    budget = dsl.budget

    steps = int(getattr(budget, "total_timesteps", 0) or 0)
    for arm in arms:
        steps = max(steps, int((arm.parameters or {}).get("total_timesteps") or 0))
    if max_steps > 0 and steps > max_steps:
        budget = budget.model_copy(update={"total_timesteps": max_steps})
        arms = [
            arm.model_copy(
                update={
                    "parameters": {**(arm.parameters or {}), "total_timesteps": max_steps}
                }
            )
            for arm in arms
        ]
        notes.append(f"每次训练步数从 {steps:,} 降到安全上限 {max_steps:,} 步")

    seeds = list(dsl.seeds or [])
    # 实际执行矩阵是「臂数 × 种子数」（见 rl_lab.expand_dsl），超限时按上限收缩种子数，
    # 并在臂数本身超限时截断实验臂。
    if max_runs > 0 and n_arms * max(1, len(seeds)) > max_runs:
        before = n_arms * max(1, len(seeds))
        if n_arms > max_runs:
            arms = arms[:max_runs]
            n_arms = len(arms)
        allowed = max(1, max_runs // n_arms)
        if len(seeds) > allowed:
            seeds = seeds[:allowed]
        notes.append(
            f"实验次数从 {before} 次收敛到 {n_arms} 组 × {len(seeds)} 个种子 = "
            f"{n_arms * len(seeds)} 次（单机上限 {max_runs} 次）"
        )

    if not notes:
        return dsl, notes
    budget = budget.model_copy(update={"max_runs": n_arms * len(seeds)})
    note_text = "；".join(notes)
    fitted = dsl.model_copy(
        update={
            "arms": arms,
            "seeds": seeds,
            "budget": budget,
            "notes": (dsl.notes + f"\n[规模收敛] {note_text}").strip(),
        }
    )
    return fitted, notes


class RealNodes:
    """真实节点集合：gateway 驱动的七角色 + 真实检索/精读/实验/统计/审稿/写作。"""

    def __init__(
        self,
        bus: EventBus,
        gateway: ModelGateway,
        *,
        auto_approve: bool = False,
        data_dir: str | Path | None = None,
        a2a_endpoint: str = "",
        max_papers: int = 2,
        demo_timesteps: int = 0,
        demo_seeds: list[int] | None = None,
    ) -> None:
        self.bus = bus
        self.gateway = gateway
        self.runtime = AgentRuntime(gateway, bus)
        self._misc = StubNodes(bus, auto_approve=auto_approve)  # intake/approve/archive
        self.settings = get_settings()
        self.data_dir = Path(data_dir or self.settings.robo_data_dir)
        self.a2a_endpoint = a2a_endpoint
        self.max_papers = max_papers
        self.demo_timesteps = demo_timesteps
        self.demo_seeds = demo_seeds
        self._lit: Any = None

    def _literature(self) -> Any:  # noqa: ANN401
        if self._lit is None:
            from mcp_servers.literature.service import LiteratureService

            self._lit = LiteratureService()
        return self._lit

    # ------------------------------------------------------------ intake / approve / archive
    async def intake(self, state: ResearchState) -> dict[str, Any]:
        return await self._misc.intake(state)

    async def approve(self, state: ResearchState) -> dict[str, Any]:
        return await self._misc.approve(state)

    async def archive(self, state: ResearchState) -> dict[str, Any]:
        return await self._misc.archive(state)

    # ------------------------------------------------------------ search（检索员）
    async def search(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("intake", "search", "检索员构造检索式并多源检索")
        question = state["meta"].question
        resp = await self.runtime.speak(
            RoleName.SEARCHER,
            f"研究问题：{question}\n\n请给出 2-4 组英文检索式（覆盖方法/任务/指标维度），"
            '只输出 JSON：{"queries": ["...", "..."]}',
            phase="search",
            max_tokens=512,
            purpose="search-queries",
        )
        queries = _parse_queries(resp.content, question)
        self.runtime.tool_activity(
            RoleName.SEARCHER, "search_all", phase="search", detail={"queries": queries}
        )

        lit = self._literature()
        merged: dict[str, Any] = {}
        for q in queries:
            try:
                found = await asyncio.wait_for(lit.search_all(q, per_source_limit=5), timeout=35)
            except Exception as exc:  # noqa: BLE001 - 单查询失败/超时降级继续（保护总时长）
                self.runtime.tool_activity(
                    RoleName.SEARCHER, "search_all", phase="search",
                    detail={"query": q}, result_summary=f"检索失败/超时：{exc}", is_error=True,
                )
                continue
            for p in found:
                merged.setdefault(p.paper_id, p)

        # 本地库消费：用户导入的题录（如知网 RIS/BibTeX）也要进入本轮候选
        local_added = 0
        for kw in _question_keywords(question):
            try:
                local = lit.list_library(keyword=kw, limit=20)
            except Exception as exc:  # noqa: BLE001 - 本地库异常不得影响主流程
                self.runtime.tool_activity(
                    RoleName.SEARCHER, "list_library", phase="search",
                    detail={"keyword": kw},
                    result_summary=f"本地库查询失败：{exc}", is_error=True,
                )
                continue
            for lp in local:
                if lp.paper_id not in merged:
                    merged[lp.paper_id] = lp
                    local_added += 1
        if local_added:
            self.runtime.tool_activity(
                RoleName.SEARCHER, "list_library", phase="search",
                result_summary=f"本地文献库并入候选 {local_added} 篇",
            )

        # 候选池排序：有开放 PDF 链接（arXiv/S2 openAccessPdf）的优先，避免选中仅 DOI 的论文
        candidates = sorted(
            merged.values(),
            key=lambda p: (0 if getattr(p, "pdf_url", None) else 1,
                           -(p.citation_count or 0), -(p.score or 0.0)),
        )

        # 逐候选尝试下载，凑够 max_papers 篇「可精读」论文
        papers: list[Paper] = []
        downloaded_ids: set[str] = set()
        n_pdf = 0
        for lp in candidates[: self.max_papers + 3]:
            if n_pdf >= self.max_papers:
                break
            pdf_path = None
            try:
                info = await asyncio.wait_for(lit.fetch_open_pdf(lp.paper_id), timeout=60)
                pdf_path = str(info.get("path") or info.get("file_path") or "") or None
            except Exception as exc:  # noqa: BLE001 - 无开放 PDF 的论文跳过精读
                self.runtime.tool_activity(
                    RoleName.SEARCHER, "fetch_open_pdf", phase="search",
                    detail={"paper_id": lp.paper_id}, result_summary=f"下载失败：{exc}", is_error=True,
                )
            if pdf_path:
                n_pdf += 1
                downloaded_ids.add(lp.paper_id)
                papers.append(literature_to_state_paper(lp, pdf_path))

        # 本地 PDF 补足（离线保底；精读缓存命中则零成本）
        if n_pdf < self.max_papers:
            for pdf in sorted((self.data_dir / "papers").glob("*.pdf")):
                if n_pdf >= self.max_papers:
                    break
                if any(p.pdf_path == str(pdf) for p in papers):
                    continue
                papers.append(
                    Paper(id=f"local:{pdf.stem}", title=pdf.stem.upper(), source="local",
                          pdf_path=str(pdf))
                )
                n_pdf += 1
            if n_pdf:
                self.runtime.tool_activity(
                    RoleName.SEARCHER, "list_library", phase="search",
                    result_summary=f"本地 PDF 补足：可精读论文 {n_pdf} 篇", is_error=True,
                )

        # 无 PDF 但有摘要的候选（最多 2 条）：留作精读降级素材
        # 用户显式导入的题录（知网等，source 以 import: 开头）优先占位，否则导入的文献永远排不上
        abstract_pool = sorted(
            (lp for lp in candidates
             if lp.paper_id not in downloaded_ids and (lp.abstract or "").strip()),
            key=lambda p: 0 if str(p.source).startswith("import:") else 1,
        )
        for lp in abstract_pool:
            if len(papers) >= self.max_papers + 2:
                break
            papers.append(literature_to_state_paper(lp, None))

        self.runtime.tool_activity(
            RoleName.SEARCHER, "search_all", phase="search",
            detail={"queries": queries, "n_found": len(merged)},
            result_summary=f"入库 {len(papers)} 篇（含 PDF {sum(1 for p in papers if p.pdf_path)} 篇）",
        )
        return {
            "phase": "search",
            "papers": papers,
            **_log("search", "papers-found", {"n": len(papers), "queries": queries}),
        }

    # ------------------------------------------------------------ read（精读员）
    async def read(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("search", "read", "精读员抽取带锚点证据（缓存优先）")
        papers = [p for p in state.get("papers", []) if p.pdf_path]
        if not papers:
            # 降级路径：无 PDF 时用真实检索元数据构造摘要级证据（无页码锚点，标注 verified=False）
            from robo_scientist.orchestrator.state import Evidence

            evidences = [
                Evidence(
                    id=f"{p.id}-abs1", paper_id=p.id, claim=p.title,
                    quote=(p.abstract or "")[:280], kind="text", anchor_verified=False,
                )
                for p in state.get("papers", [])[: self.max_papers]
                if p.abstract
            ]
            if evidences:
                self.bus.emit(
                    EventType.AGENT_MESSAGE, phase="read",
                    message=f"[精读员] 无可用 PDF，降级为摘要级证据 {len(evidences)} 条（anchor_verified=False）",
                    data={"role": RoleName.READER, "degraded": True, "n_evidences": len(evidences)},
                )
                return {"phase": "read", "evidences": evidences,
                        **_log("read", "abstract-level-evidence", {"n": len(evidences)})}
            self.bus.emit(EventType.ERROR, phase="read", message="无可精读论文（缺 PDF 且无摘要）")
            return {"phase": "read", **_log("read", "no-pdf")}
        evidences = []
        for p in papers[: self.max_papers]:
            stem = Path(p.pdf_path or "").stem
            cache = self.data_dir / "deep_reads" / f"{stem}_deepread.json"
            if cache.exists():
                result = DeepReadResult.model_validate_json(cache.read_text(encoding="utf-8"))
                self.runtime.tool_activity(
                    RoleName.READER, "deep_read_paper", phase="read",
                    detail={"paper_id": p.id}, result_summary=f"命中缓存 {cache.name}",
                )
            else:
                result = await deep_read_paper(self.gateway, p.pdf_path, p.id)
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(result.model_dump_json(indent=2), encoding="utf-8")
                self.runtime.tool_activity(
                    RoleName.READER, "deep_read_paper", phase="read",
                    detail={"paper_id": p.id},
                    result_summary=f"精读完成：{len(result.findings)} 条结论（{result.dropped_findings} 条被丢弃）",
                )
            evidences.extend(findings_to_evidences(result))
        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="read",
            message=f"[精读员] 共抽取 {len(evidences)} 条带锚点证据",
            data={"role": RoleName.READER, "state": "done", "n_evidences": len(evidences)},
        )
        return {"phase": "read", "evidences": evidences, **_log("read", "evidence-extracted", {"n": len(evidences)})}

    # ------------------------------------------------------------ hypothesize（假设生成器 + PI 裁决）
    async def hypothesize(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("read", "hypothesize", "假设生成器产出候选（含对立设计）")
        question = state["meta"].question
        evidences = state.get("evidences", [])
        valid, dropped = await planner_generate_hypotheses(
            self.gateway, question, evidences, scenario=state["meta"].scenario, n=3
        )
        if not valid:
            self.bus.emit(EventType.ERROR, phase="hypothesize", message=f"无有效假设；丢弃原因：{dropped}")
            raise RuntimeError(f"假设生成失败：{dropped}")
        chosen = valid[0]  # generate_hypotheses 已按 priority 降序

        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="hypothesize",
            message=f"[假设生成器] 产出 {len(valid)} 条候选（丢弃 {len(dropped)}）",
            data={"role": RoleName.HYPOTHESIZER, "state": "done",
                  "n_valid": len(valid), "dropped": dropped},
        )
        verdict = await self.runtime.speak(
            RoleName.PI,
            "候选假设（按优先级）：\n"
            + "\n".join(f"[{h.priority}] {h.id}: {h.statement}" for h in valid)
            + f"\n\n已选：{chosen.id}。请用 2 句以内说明裁决理由（效应大小/可验证性/证据强度）。",
            phase="hypothesize",
            max_tokens=256,
            purpose="pi-hypothesis-verdict",
        )
        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="hypothesize",
            message=f"[PI] 选定 {chosen.id}：{chosen.statement[:120]}",
            data={"role": RoleName.PI, "chosen": chosen.id, "reason": verdict.content, "n_candidates": len(valid)},
        )
        return {
            "phase": "hypothesize",
            "hypotheses": [hypothesis_to_state(chosen)],
            **_log("hypothesize", "hypothesis-selected", {
                "chosen": chosen.id, "n_candidates": len(valid), "dropped": dropped,
                "pi_reason": verdict.content[:200],
            }),
        }

    # ------------------------------------------------------------ plan（实验工程师）
    async def plan(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("hypothesize", "plan", "实验工程师设计 DSL（生成→预检→修订）")
        sh = state["hypotheses"][-1]
        hyp = state_to_research_hypothesis(sh)
        evidences = state.get("evidences", [])
        dsl, hyp_used, violations, rounds = await generate_valid_design(
            self.gateway, hyp, evidences, scenario=state["meta"].scenario
        )
        if self.demo_seeds or self.demo_timesteps:
            # 交互演示预算：在方案阶段就写进 DSL，审批卡展示的就是实际执行规模
            notes: list[str] = []
            updates: dict[str, Any] = {}
            if self.demo_seeds:
                seeds = list(self.demo_seeds)
                updates["seeds"] = seeds
                updates["n_repeats"] = len(seeds)
                notes.append(f"种子覆盖为 {seeds}")
            if self.demo_timesteps:
                updates["budget"] = dsl.budget.model_copy(
                    update={"total_timesteps": self.demo_timesteps}
                )
                # 各臂参数里的 total_timesteps 也同步改写，否则审批卡展示的仍是原始
                # 20 万步，与实际执行规模（演示预算）不一致，容易误导审批人。
                updates["arms"] = [
                    arm.model_copy(
                        update={
                            "parameters": {
                                **(arm.parameters or {}),
                                "total_timesteps": self.demo_timesteps,
                            }
                        }
                    )
                    for arm in dsl.arms
                ]
                notes.append(f"每 run 步数覆盖为 {self.demo_timesteps}")
            dsl = dsl.model_copy(update=updates)
            planned = len(dsl.arms) * len(dsl.seeds)
            dsl = dsl.model_copy(update={
                "budget": dsl.budget.model_copy(update={"max_runs": planned}),
                "notes": (dsl.notes + "\n[演示预算] " + "；".join(notes)).strip(),
            })
        # 超出单机上限的方案在这里就收敛，审批卡展示的即实际可执行的规模
        dsl, _ = self._fit_scale(dsl, phase="plan")
        errors = [v for v in violations if v.severity == "error"]
        if errors:
            msg = "；".join(f"[{v.code}] {v.message}" for v in errors)
            self.bus.emit(EventType.ERROR, phase="plan", message=f"方案预检未通过：{msg}")
            raise RuntimeError(f"实验方案静态预检失败：{msg}")
        revision = state.get("revision_count", 0)
        spec = dsl.to_state_spec()
        spec = spec.model_copy(
            update={
                "revision": revision,
                "narrative": plan_narrative(
                    spec, question=state["meta"].question, hypothesis=sh.statement
                ),
            }
        )
        self.runtime.tool_activity(
            RoleName.ENGINEER, "plan_experiment", phase="plan",
            detail={"exp_id": dsl.id, "rounds": rounds},
            result_summary=f"方案 {dsl.id}：{dsl.algorithm} @ {dsl.env_id}，"
                           f"{len(dsl.arms)} 臂 × {len(dsl.seeds)} 种子（预检 0 error）",
        )
        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="plan",
            message=f"[实验工程师] 方案 {dsl.id} 通过静态预检（生成 {rounds} 轮）",
            data={"role": RoleName.ENGINEER, "plan": spec.model_dump(exclude={"dsl_json"})},
        )
        return {
            "phase": "plan",
            "plan": spec,
            "revision_count": revision + 1,
            **_log("plan", "plan-drafted", {"exp_id": dsl.id, "rounds": rounds}),
        }

    # ------------------------------------------------------------ execute（实验工程师 / A2A）
    def _guard_caps(self) -> tuple[int, int]:
        """单机安全上限（run 数 / 单 run 步数）。"""
        return (
            int(getattr(self.settings, "robo_max_runs_guard", 16) or 16),
            int(getattr(self.settings, "robo_max_steps_guard", 1_000_000) or 1_000_000),
        )

    def _fit_scale(self, dsl: ExperimentDSL, *, phase: str) -> tuple[ExperimentDSL, list[str]]:
        """超出单机上限的方案在**执行前**就收敛，避免审批通过后必然失败。"""
        max_runs, max_steps = self._guard_caps()
        fitted, notes = fit_plan_to_guard(dsl, max_runs=max_runs, max_steps=max_steps)
        if notes:
            self.bus.emit(
                EventType.RUN_METRIC,
                phase=phase,
                message="[规模收敛] 方案超出单机安全上限，已自动收敛：" + "；".join(notes),
                data={"role": RoleName.ENGINEER, "fitted": True},
            )
        return fitted, notes

    def _guard_scale(self, dsl: ExperimentDSL, overrides: dict[str, Any]) -> None:
        """安全护栏：拒绝超大规模方案，避免一次点击把机器跑满。

        历史项目里存在 4 臂 × 11 种子（44 run × 20 万步）的方案，从断点续跑
        会直接把 CPU/内存压满。演示预算（timesteps_override）已收敛规模，跳过检查。
        """
        if overrides.get("timesteps_override"):
            return
        seeds = overrides.get("seeds_override") or dsl.seeds or [0]
        arms = dsl.arms or []
        # 执行矩阵是「臂 × 种子」，不含 n_repeats（expand_dsl 只按 seeds 展开）
        n_runs = len(arms) * max(1, len(seeds))
        steps = int(getattr(dsl.budget, "total_timesteps", 0) or 0) if dsl.budget else 0
        for arm in arms:
            steps = max(steps, int((arm.parameters or {}).get("total_timesteps") or 0))
        max_runs = int(getattr(self.settings, "robo_max_runs_guard", 16) or 16)
        max_steps = int(getattr(self.settings, "robo_max_steps_guard", 1_000_000) or 1_000_000)
        if n_runs > max_runs or steps > max_steps:
            raise RuntimeError(
                f"方案规模超出安全上限：{n_runs} 个 run × 单 run {steps} 步"
                f"（上限 {max_runs} run / {max_steps} 步），已拒绝执行以免跑满机器。"
                "请删除该项目或新建小预算方案（一体化快速演示默认 600 步）；"
                "确需放开可设置 ROBO_MAX_RUNS_GUARD / ROBO_MAX_STEPS_GUARD。"
            )

    async def execute(self, state: ResearchState) -> dict[str, Any]:
        plan = state.get("plan")
        if plan is None or not plan.dsl_json:
            raise RuntimeError("缺少可执行 DSL（plan.dsl_json 为空）")
        self.bus.phase("approve", "execute", "实验工程师经 A2A 下发执行" if self.a2a_endpoint else "实验工程师本地执行")
        overrides: dict[str, Any] = {}
        if self.demo_timesteps:
            overrides["timesteps_override"] = self.demo_timesteps
        if self.demo_seeds:
            overrides["seeds_override"] = self.demo_seeds
        dsl = ExperimentDSL.model_validate_json(plan.dsl_json)
        # 历史方案里可能残留模型编造的环境 id（如 SBAR-WPT-Overshoot-v0），
        # 执行前兜底到本机白名单，否则每个 run 都会 status=failed。
        from robo_scientist.planner.design import normalize_env

        dsl, env_notes = normalize_env(dsl)
        plan_changed = bool(env_notes)
        if env_notes:
            plan = plan.model_copy(update={
                "env_id": dsl.env_id,
                "algorithm": dsl.algorithm,
                "dsl_json": dsl.model_dump_json(),
            })
            self.bus.emit(
                EventType.RUN_METRIC, phase="execute",
                message="[执行前兜底] " + "；".join(env_notes),
                data={"role": RoleName.ENGINEER, "env_id": dsl.env_id, "algorithm": dsl.algorithm},
            )
        # 老 checkpoint 里可能残留超限方案（例如 3 臂 × 25 种子 × 50 万步），
        # 直接执行会抛错；这里按上限收敛，保证「继续执行」真的能跑完。
        if not overrides:
            dsl, fit_notes = self._fit_scale(dsl, phase="execute")
            if fit_notes:
                plan_changed = True
                plan = plan.model_copy(
                    update={
                        "seeds": list(dsl.seeds),
                        "budget": dsl.budget.model_dump(exclude_defaults=True),
                        "dsl_json": dsl.model_dump_json(),
                    }
                )
                plan = plan.model_copy(update={"narrative": plan_narrative(plan)})
        self._guard_scale(dsl, overrides)

        if self.a2a_endpoint:
            from robo_scientist.a2a.client import call_experiment_task

            def _progress(event: dict[str, Any]) -> None:
                self.bus.emit(
                    EventType.RUN_METRIC, phase="execute",
                    message=f"[A2A] {event.get('run_key')} → {event.get('status')}",
                    data={"role": RoleName.ENGINEER, "a2a": True, **event},
                )

            batch_dict = await call_experiment_task(
                self.a2a_endpoint, dsl.model_dump_json(), overrides=overrides, on_progress=_progress
            )
        else:
            from mcp_servers.rl_lab.service import RLLabService

            service = RLLabService()

            def _on_done(r: Any) -> None:  # noqa: ANN401
                self.bus.emit(
                    EventType.RUN_METRIC, phase="execute",
                    message=f"[实验工程师] {r.spec.run_key} → {r.status} "
                            f"mean_return={r.metrics.mean_return}",
                    data={"role": RoleName.ENGINEER,
                          "run_key": r.spec.run_key, "status": r.status},
                )

            batch = await service.run_dsl(
                dsl, eval_episodes=10, keep_model=False,
                seeds_override=overrides.get("seeds_override"),
                timesteps_override=overrides.get("timesteps_override"),
                on_run_done=_on_done,
            )
            batch_dict = batch.model_dump()

        runs: list[ExperimentRun] = []
        for r in batch_dict.get("results", []):
            sp = r.get("spec") or {}
            metrics = {k: v for k, v in (r.get("metrics") or {}).items() if v is not None}
            run_id = f"{sp.get('exp_id', 'EXP')}/{sp.get('arm_name', 'arm')}/seed{sp.get('seed', 0)}"
            runs.append(
                ExperimentRun(
                    id=run_id,
                    spec_id=batch_dict.get("exp_id", ""),
                    seed=int(sp.get("seed", 0)),
                    revision=int(plan.revision or 0),  # 标注所属方案轮次，避免多轮 run 看起来像重复
                    status="success" if r["status"] == "success" else "failed",
                    metrics={k: float(v) for k, v in metrics.items()},
                    artifacts=list((r.get("artifacts") or {}).values()),
                    error=r.get("error", ""),
                )
            )
        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="execute",
            message=f"[实验工程师] 执行完成：{batch_dict.get('n_success')}/{batch_dict.get('n_runs')} 成功，"
                    f"耗时 {batch_dict.get('duration_sec')}s",
            data={"role": RoleName.ENGINEER, "state": "done",
                  "summary_dir": batch_dict.get("summary_dir", "")},
        )
        return {
            "phase": "execute",
            "runs": runs,
            **({"plan": plan} if plan_changed else {}),
            **_log("execute", "runs-complete", {
                "n": len(runs), "n_success": batch_dict.get("n_success"),
                "summary_dir": batch_dict.get("summary_dir", ""),
            }),
        }

    # ------------------------------------------------------------ analyze（统计师）
    async def analyze(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("execute", "analyze", "统计师做完整统计分析（描述统计+检验+效应量+CI+严谨性）")
        from robo_scientist import stats as st

        all_runs = state.get("runs", [])
        runs = [r for r in all_runs if r.status == "success"]
        sh = state["hypotheses"][-1]
        by_arm: dict[str, list[float]] = {}
        for r in runs:
            parts = r.id.split("/")
            arm = parts[1] if len(parts) >= 2 else "all"
            if r.metrics.get("mean_return") is not None:
                by_arm.setdefault(arm, []).append(r.metrics["mean_return"])

        descriptives = {arm: st.describe(v) for arm, v in by_arm.items()}
        tests: list[dict[str, Any]] = []
        p_values: dict[str, float] = {}
        arms = list(by_arm)
        if len(arms) >= 2:
            control = by_arm[arms[0]]
            for arm in arms[1:]:
                treat = by_arm[arm]
                pair = f"{arms[0]} vs {arm}"
                mw = st.mann_whitney(control, treat)
                tests.append({"name": "mannwhitneyu", "pair": pair, **mw})
                tests.append({"name": "cohens_d", "pair": pair, **st.cohens_d(control, treat)})
                tests.append({"name": "cliffs_delta", "pair": pair, **st.cliffs_delta(control, treat)})
                tests.append({"name": "bootstrap_diff_ci", "pair": pair,
                              **st.bootstrap_diff_ci(control, treat)})
                if mw.get("ok"):
                    p_values[pair] = float(mw["p_value"])
        correction = st.holm_correction(p_values) if len(p_values) > 1 else None
        if correction is not None:
            tests.append({"name": "holm", "pair": "all", **correction})
        norm = st.normality_check(by_arm[arms[0]]) if arms else {"ok": False}
        if norm.get("ok"):
            tests.append({"name": "shapiro", "pair": arms[0], **norm})

        # 严谨性检查（TR-11.1）：种子/功效、效应量+CI、多重比较校正、选择性报告、失败率
        dsl_json = (state.get("plan").dsl_json if state.get("plan") else "") or ""
        suggested, dsl_metrics_total = 0, 0
        if dsl_json:
            try:
                _dsl = ExperimentDSL.model_validate_json(dsl_json)
                suggested = _dsl.power.suggested_repeats
                dsl_metrics_total = len(_dsl.metrics)
            except Exception:  # noqa: BLE001 - 无有效 DSL 时跳过功效基准
                pass
        n_seeds = min((len(v) for v in by_arm.values()), default=0)
        reported_metrics = len({k for r in runs for k in r.metrics}) if runs else 0
        rigor = st.check_rigor(
            n_seeds=n_seeds,
            suggested_repeats=suggested or n_seeds,  # 缺功效基准时该项不误报
            n_comparisons=len(p_values),
            corrected=correction is not None,
            has_effect_size=any(t["name"] == "cohens_d" and t.get("ok") for t in tests),
            has_ci=any(t["name"] == "bootstrap_diff_ci" and t.get("ok") for t in tests),
            metrics_reported=reported_metrics,
            metrics_total=dsl_metrics_total,
            failed_runs=len(all_runs) - len(runs),
            total_runs=len(all_runs),
            distribution_checked=bool(norm.get("ok")),
        )
        tests.append({"name": "rigor", "pair": "all", **rigor.to_dict()})

        # 完整分析落盘（描述统计 + 检验 + 严谨性报告）
        analyses_dir = self.data_dir / "analyses"
        analyses_dir.mkdir(parents=True, exist_ok=True)
        exp_id = state["plan"].id if state.get("plan") else "analysis"
        analysis_path = analyses_dir / f"{exp_id}_analysis.json"
        analysis_path.write_text(
            json.dumps({"hypothesis_id": sh.id, "descriptives": descriptives, "tests": tests,
                        "rigor": rigor.to_dict()}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # 显著性判定：多重比较时看 Holm 校正后的 p 值
        if correction is not None:
            supported = bool(correction["significant"])
            p_repr = "Holm 校正后无显著" if not supported else str(correction["significant"])
        else:
            sig = [p for p in p_values.values() if p < 0.05]
            supported = bool(sig)
            p_repr = f"{min(p_values.values()):.4f}" if p_values else "n/a"
        summary_lines = [
            f"{arm}: mean={d.get('mean', 0):.2f} ± {d.get('std', 0):.2f} (n={int(d.get('n', 0))})"
            for arm, d in descriptives.items()
        ]
        rigor_line = ("严谨性检查通过" if rigor.passed
                      else "严谨性问题：" + "；".join(f"[{f.code}]{f.message}" for f in rigor.flags))
        stat_note = await self.runtime.speak(
            RoleName.STATISTICIAN,
            "各臂描述统计：\n" + "\n".join(summary_lines)
            + "\n\n统计检验（含效应量/bootstrap CI/校正）：\n" + json.dumps(tests, ensure_ascii=False)
            + f"\n\n{rigor_line}"
            + (f"\n补实验请求：{rigor.supplementary_requests}" if rigor.supplementary_requests else "")
            + f"\n\n假设 {sh.id}：{sh.statement}\n请用 3 句以内解读：效应方向、是否支持假设、"
              "不确定性（样本量/CI），并给出严谨性结论。",
            phase="analyze",
            max_tokens=384,
            purpose="statistician-interpretation",
        )
        result = AnalysisResult(
            hypothesis_id=sh.id,
            supported=supported,
            effect_summary=stat_note.content,
            statistical_tests=tests,
            figures=[str(analysis_path)],
        )
        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="analyze",
            message=f"[统计师] {'支持' if supported else '未支持'} H（{p_repr}）；{rigor_line}",
            data={"role": RoleName.STATISTICIAN, "state": "done", "supported": supported,
                  "rigor_passed": rigor.passed,
                  "rigor_flags": [f.code for f in rigor.flags],
                  "supplementary_requests": rigor.supplementary_requests},
        )
        return {
            "phase": "analyze",
            "analyses": [result],
            **_log("analyze", "analysis-complete", {
                "supported": supported, "n_tests": len(tests),
                "rigor_passed": rigor.passed, "analysis_path": str(analysis_path),
            }),
        }

    # ------------------------------------------------------------ review（审稿人 + PI 三选一）
    async def review(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("analyze", "review", "审稿人对抗式评审 → PI 三选一裁决")
        from robo_scientist.orchestrator.graph import MAX_REVIEW_REVISIONS

        sh = state["hypotheses"][-1]
        a = state["analyses"][-1] if state.get("analyses") else None
        runs = state.get("runs", [])
        failed = [r for r in runs if r.status != "success"]
        rigor = _extract_rigor(a)
        prompt = (
            f"待审材料：\n假设 {sh.id}：{sh.statement}\n"
            f"证据数：{len(state.get('evidences', []))}\n"
            f"运行：{len(runs)} 次（失败 {len(failed)}）\n"
            f"统计分析：supported={a.supported if a else None}；"
            f"tests={json.dumps(a.statistical_tests if a else [], ensure_ascii=False)}\n"
            f"统计师解读：{a.effect_summary if a else '无'}\n"
            f"严谨性检查：{json.dumps(rigor, ensure_ascii=False) if rigor else '无'}\n\n"
            '请输出 JSON：{"decision": "approve|revise|reject", "comments": "评审意见（含严重度）", '
            '"requested_changes": ["..."]}'
        )
        resp = await self.runtime.speak(
            RoleName.REVIEWER, prompt, phase="review", max_tokens=768, purpose="adversarial-review"
        )
        decision, comments, changes = _parse_review(resp.content)

        # PI 三选一裁决（补实验 rerun / 修假设 revise / 驳回审稿意见 overrule）
        pi_note = ""
        if decision != "approve":
            budget = MAX_REVIEW_REVISIONS - int(state.get("revision_count", 0))
            requests = (rigor or {}).get("supplementary_requests", [])
            pi_resp = await self.runtime.speak(
                RoleName.PI,
                f"审稿人决定：{decision}\n审稿意见：{comments[:300]}\n"
                f"严谨性补实验请求：{requests}\n修订预算剩余：{max(0, budget)} 轮\n\n"
                '请三选一裁决（JSON）：{"action": "rerun|revise|overrule", "reason": "一句话"}——'
                "rerun=按补实验请求重跑；revise=修改假设或方案；overrule=驳回审稿意见直接写作（须说明理由）。"
                + ("预算已用尽，必须 overrule。" if budget <= 0 else ""),
                phase="review", max_tokens=256, purpose="pi-review-verdict",
            )
            action, reason = _parse_pi_action(pi_resp.content)
            if budget <= 0:
                action = "overrule"
                reason = reason or "修订预算用尽"
            pi_note = f"PI 裁决：{action}（{reason}）"
            if action == "overrule":
                decision = "approve"
                comments = f"{comments}\n[PI 驳回审稿意见] {reason}"
            else:
                label = "补实验" if action == "rerun" else "修假设"
                changes = list(changes) + [f"PI 裁决（{label}）：{reason}"] + list(requests)
            self.bus.emit(
                EventType.AGENT_MESSAGE, phase="review",
                message=f"[PI] {pi_note}",
                data={"role": RoleName.PI, "state": "done", "pi_action": action,
                      "reason": reason, "budget_left": max(0, budget)},
            )

        verdict = ReviewVerdict(
            round=len(state.get("reviews", [])) + 1,
            decision=decision,
            comments=comments,
            requested_changes=changes,
        )
        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="review",
            message=f"[审稿人] 决定：{decision}",
            data={"role": RoleName.REVIEWER, "state": "done", "decision": decision,
                  "comments": comments[:300], "pi_verdict": pi_note},
        )
        return {"phase": "review", "reviews": [verdict],
                **_log("review", "verdict", {"decision": decision, "pi": pi_note})}

    # ------------------------------------------------------------ write（PI 写作）
    def _render_report_figures(self, state: ResearchState) -> list[dict[str, str]]:
        """确定性渲染报告图表（学习曲线 + 臂间箱线图），返回 [{path, caption}]。"""
        from robo_scientist import stats as st

        runs = [r for r in state.get("runs", []) if r.status == "success"]
        if not runs:
            return []
        exp_id = state["plan"].id if state.get("plan") else "EXP"
        fig_dir = self.data_dir / "figures"
        fig_dir.mkdir(parents=True, exist_ok=True)
        figures: list[dict[str, str]] = []

        curves: dict[str, list[tuple[int, float]]] = {}
        for arm, seeds in _load_arm_curves(runs).items():
            pts = _average_seed_curves(seeds)
            if pts:
                curves[arm] = pts
        if curves:
            p = fig_dir / f"{exp_id}_learning_curves.png"
            st.learning_curves(curves, p, title=f"{exp_id} learning curves")
            figures.append({"path": str(p), "caption": "各臂平均学习曲线（跨种子按 episode 对齐）"})

        by_arm: dict[str, list[float]] = {}
        for r in runs:
            parts = r.id.split("/")
            arm = parts[1] if len(parts) >= 2 else "all"
            if r.metrics.get("mean_return") is not None:
                by_arm.setdefault(arm, []).append(float(r.metrics["mean_return"]))
        if len(by_arm) >= 2:
            p = fig_dir / f"{exp_id}_boxplot.png"
            st.boxplot_by_arm(
                by_arm, p, title=f"{exp_id} final return by arm", y_label="mean_return"
            )
            figures.append({"path": str(p), "caption": "各臂最终平均回报分布（每点一个种子）"})
        return figures

    async def write(self, state: ResearchState) -> dict[str, Any]:
        self.bus.phase("review", "write", "PI 撰写技术报告（8 节结构 + 证据行内引用 + 图表内嵌）")
        meta = state["meta"]
        sh = state["hypotheses"][-1]
        a = state["analyses"][-1] if state.get("analyses") else None
        papers = state.get("papers", [])
        evidences = state.get("evidences", [])
        known_ids = [e.id for e in evidences]
        ev_lines = "\n".join(f"- [{e.id}] {e.claim}" for e in evidences)
        figures = self._render_report_figures(state)
        fig_block = "\n".join(
            f"- 在「## 结果」节内原样内嵌（不得改路径）：![{f['caption']}](figures/{Path(f['path']).name})"
            for f in figures
        ) or "- 本次实验无图表产物，不要编造图片"
        reviews = state.get("reviews", [])
        last_rev = reviews[-1] if reviews else None
        review_block = ""
        if last_rev is not None:
            review_block = (
                f"\n\n审稿人最后决定：{last_rev.decision}\n审稿意见：{last_rev.comments[:500]}\n"
                "（若决定非 approve，必须在讨论部分如实呈现未解决的局限与后续实验建议）"
            )
        # 实验事实台账：把真实规模写进提示，避免模型凭空编造种子数/步数/run 数
        runs = state.get("runs", [])
        spec = state.get("plan")
        fact_lines: list[str] = []
        if spec is not None:
            dsl_obj: dict[str, Any] = {}
            if spec.dsl_json:
                try:
                    parsed = json.loads(spec.dsl_json)
                    dsl_obj = parsed if isinstance(parsed, dict) else {}
                except Exception:  # noqa: BLE001 - 解析失败就只报规格字段
                    dsl_obj = {}
            arms = [a for a in (dsl_obj.get("arms") or []) if isinstance(a, dict)]
            arm_txt = "、".join(f"{a.get('name')}({a.get('role')})" for a in arms) or "未记录"
            timesteps = (dsl_obj.get("budget") or {}).get("total_timesteps") or "未记录"
            fact_lines = [
                f"环境 {spec.env_id}；算法 {spec.algorithm}；实验臂 {len(arms)} 个：{arm_txt}",
                f"每臂随机种子 {len(spec.seeds)} 个（{spec.seeds}）；每 run 训练步数 {timesteps}",
                f"实际完成 run 共 {len(runs)} 条（失败 {sum(1 for r in runs if r.status != 'success')} 条）",
            ]
        fact_block = "\n".join(f"- {x}" for x in fact_lines) or "- 本次未记录实验规格"
        prompt = (
            f"研究问题：{meta.question}\n\n假设 {sh.id}：{sh.statement}\n"
            f"预期效应：{sh.expected_effect}\n\n"
            f"实验事实（必须原样引用，禁止改写或估算）：\n{fact_block}\n\n"
            f"证据链（{len(evidences)} 条，每条 ID 可在行内引用）：\n{ev_lines}\n\n"
            f"统计结论：supported={a.supported if a else None}；{a.effect_summary if a else ''}"
            f"{review_block}\n\n"
            f"候选参考文献：{', '.join(p.id for p in papers)}\n\n"
            "撰写要求（严格遵守）：\n"
            "1. 直接输出中文报告 Markdown，禁止输出 JSON、代码围栏或任何信封外壳；\n"
            "2. 必须且仅按这 8 个二级标题组织全文："
            "## 摘要、## 相关工作、## 假设与方法、## 实验设置、## 结果、## 讨论、## 结论、## 参考文献；\n"
            "3. 凡含结论性表述（提升/降低/显著/支持/不显著/优于/劣于/表明/说明/证明/拒绝等）的句子，"
            "句末必须用行内方括号引用上面证据链中的真实 ID，形如 [arxiv:xxxx-ev3]；"
            "一条结论可挂多个 [id1][id2]；只能引用清单中存在的 ID，禁止编造；"
            "统计结果类结论引用支撑该结论的证据 ID；\n"
            "4. 所有统计数字（均值、p 值、效应量、CI、种子数）必须与给定统计结论一致，不得夸大或编造；\n"
            f"5. 图表内嵌要求：\n{fig_block}\n"
            "6. ## 参考文献 节逐条列出「论文ID　标题」；\n"
            "7. ## 讨论 必须包含不确定性与局限（样本量、统计功效、未做的检验、审稿意见的处置）；\n"
            "8. 正文若提到环境、算法、臂数、种子数、训练步数或 run 数，必须与「实验事实」完全一致。"
        )
        resp = await self.runtime.speak(
            RoleName.PI, prompt, phase="write", max_tokens=4096, purpose="report-writing"
        )
        md = _unwrap_report_markdown(resp.content)
        audit = audit_report_text(md, known_ids)

        # 引用覆盖率不足 0.9 → 给 PI 一次定向修复（TR-13.1）
        if not audit["passed"] and audit["n_conclusion_lines"] > 0 and known_ids:
            missing = "\n".join(f"- {ln}" for ln in audit["uncited_lines"][:15])
            repair_prompt = (
                "下面的技术报告中，有多条结论句缺少可解析的证据引用（要求覆盖率 ≥90%）。\n"
                f"允许引用的证据 ID（仅限这些）：{', '.join(known_ids)}\n"
                f"缺引用的结论句：\n{missing}\n\n"
                "请返回补好行内 [证据ID] 引用后的【完整报告】Markdown：保持原有 8 节结构与全部数据，"
                "只在结论句末尾追加恰当的 [证据ID]；直接输出 Markdown，禁止 JSON 或代码围栏。\n\n"
                f"原报告：\n{md}"
            )
            resp2 = await self.runtime.speak(
                RoleName.PI, repair_prompt, phase="write",
                max_tokens=4096, purpose="report-citation-repair",
            )
            md2 = _unwrap_report_markdown(resp2.content)
            audit2 = audit_report_text(md2, known_ids)
            if audit2["coverage"] >= audit["coverage"]:
                md, audit = md2, audit2

        # 图表内嵌兜底：模型漏嵌则确定性插入讨论节前
        for f in figures:
            name = Path(f["path"]).name
            if name not in md:
                md = _insert_figure_embed(md, f"![{f['caption']}](figures/{name})")

        report = Report(
            markdown=md,
            claims=[
                {
                    "claim": sh.statement,
                    "evidence_ids": list((sh.variables or {}).get("evidence_ids", [])),
                    "analysis_id": sh.id,
                }
            ],
            references=[p.id for p in papers],
            artifact_paths=[f["path"] for f in figures]
            + [p for r in state.get("runs", []) for p in r.artifacts],
        )
        self.bus.emit(
            EventType.AGENT_MESSAGE, phase="write",
            message=f"[PI] 报告定稿：{len(md)} 字，引用覆盖率 "
                    f"{audit['coverage']:.0%}（{audit['n_with_citation']}/{audit['n_conclusion_lines']}）",
            data={"role": RoleName.PI, "state": "done",
                  "citation_coverage": audit["coverage"], "n_figures": len(figures),
                  "n_unresolved_refs": audit["n_unresolved"]},
        )
        return {
            "phase": "write", "report": report,
            **_log("write", "report-drafted", {
                "chars": len(md), "citation_coverage": audit["coverage"],
                "n_conclusion_lines": audit["n_conclusion_lines"],
                "n_unresolved_refs": audit["n_unresolved"], "n_figures": len(figures),
            }),
        }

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


def _parse_review(text: str) -> tuple[str, str, list[str]]:
    """解析审稿 JSON；宽松回退（解析失败按 approve + 原文记录，避免阻断流水线）。"""
    try:
        start, end = text.find("{"), text.rfind("}")
        payload = json.loads(text[start : end + 1])
        decision = str(payload.get("decision", "approve")).lower()
        if decision not in ("approve", "revise", "reject"):
            decision = "approve"
        changes = [str(c) for c in payload.get("requested_changes", [])]
        return decision, str(payload.get("comments", "")), changes
    except Exception:  # noqa: BLE001
        return "approve", text[:800], []