"""研究流水线全局状态：领域模型（pydantic）+ LangGraph State(TypedDict)。"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- 领域模型
class ProjectMeta(BaseModel):
    thread_id: str
    title: str
    question: str
    scenario: Literal["rl", "ros2"] = "rl"
    created_ts: float = 0.0


class Paper(BaseModel):
    id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    source: str = "arxiv"
    abstract: str = ""
    url: str = ""
    pdf_path: str | None = None
    is_stub: bool = False


class Evidence(BaseModel):
    """证据链单元：claim 必须可回溯到 paper + 引文/图表定位。"""

    id: str
    paper_id: str
    claim: str
    quote: str = ""
    kind: Literal["text", "chart", "metric", "method"] = "text"
    page: int | None = None
    figure_ref: str | None = None
    citation_number: int | None = None
    anchor_verified: bool = False
    is_stub: bool = False


class Hypothesis(BaseModel):
    id: str
    statement: str
    rationale: str = ""
    variables: dict[str, Any] = Field(default_factory=dict)
    expected_effect: str = ""
    is_stub: bool = False


class ExperimentSpec(BaseModel):
    """实验方案 DSL（执行者无关；sandbox/rl_lab 按 scenario 解释）。"""

    id: str
    name: str
    scenario: Literal["rl", "ros2"] = "rl"
    env_id: str = ""
    algorithm: str = ""
    parameters: dict[str, Any] = Field(default_factory=dict)
    seeds: list[int] = Field(default_factory=lambda: [0, 1, 2])
    budget: dict[str, Any] = Field(default_factory=dict)
    metrics: list[str] = Field(default_factory=list)
    revision: int = 0
    is_stub: bool = False
    dsl_json: str = ""  # 完整实验 DSL（planner.ExperimentDSL）序列化投影，供执行器展开
    narrative: str = ""  # 面向人的中文方案说明（不含参数名/代码）


class ExperimentRun(BaseModel):
    id: str
    spec_id: str
    seed: int
    revision: int = 0  # 所属方案轮次（多轮修订时区分同名 run）
    status: Literal["running", "success", "failed"] = "running"
    metrics: dict[str, float] = Field(default_factory=dict)
    artifacts: list[str] = Field(default_factory=list)  # metrics.json/curves.csv/figures/logs
    logs: str = ""
    error: str = ""
    is_stub: bool = False


class AnalysisResult(BaseModel):
    hypothesis_id: str
    supported: bool
    effect_summary: str = ""
    statistical_tests: list[dict[str, Any]] = Field(default_factory=list)
    figures: list[str] = Field(default_factory=list)
    is_stub: bool = False


class ReviewVerdict(BaseModel):
    round: int = 1
    decision: Literal["approve", "revise", "reject"] = "approve"
    comments: str = ""
    requested_changes: list[str] = Field(default_factory=list)
    is_stub: bool = False


class Report(BaseModel):
    markdown: str = ""
    claims: list[dict[str, Any]] = Field(default_factory=list)  # {claim, evidence_ids[]}
    references: list[str] = Field(default_factory=list)
    artifact_paths: list[str] = Field(default_factory=list)
    is_stub: bool = False


class Approval(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = ""
    reviewer: str = "human"
    #: 勾选后，后续审稿驳回产生的修订方案不再逐轮打断，沿用本次授权
    apply_to_revisions: bool = False


class DecisionLogEntry(BaseModel):
    ts: float
    node: str
    action: str
    detail: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------- LangGraph state
def _append(left: list | None, right: list | None) -> list:
    return (left or []) + (right or [])


class ResearchState(TypedDict, total=False):
    meta: ProjectMeta
    phase: str
    papers: Annotated[list[Paper], _append]
    evidences: Annotated[list[Evidence], _append]
    hypotheses: Annotated[list[Hypothesis], _append]
    plan: ExperimentSpec | None
    runs: Annotated[list[ExperimentRun], _append]
    analyses: Annotated[list[AnalysisResult], _append]
    reviews: Annotated[list[ReviewVerdict], _append]
    report: Report | None
    approval: Approval | None
    decision_log: Annotated[list[DecisionLogEntry], _append]
    revision_count: int
    error: str | None
