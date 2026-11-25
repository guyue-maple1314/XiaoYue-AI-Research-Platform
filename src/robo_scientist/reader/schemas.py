"""精读 agent 数据契约：每条结论（Finding）必须携带经过程序化校验的证据锚点（TR-6.2 / FR-12）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AnchorKind = Literal["page_quote", "citation", "figure"]
FindingKind = Literal["claim", "method", "metric", "limitation"]


class EvidenceAnchor(BaseModel):
    """证据锚点：结论 → 原文位置。三种形态至少其一，均须通过 verify 层校验。"""

    kind: AnchorKind
    page: int | None = None  # 0-based
    quote: str = ""  # page_quote：原文逐字片段（程序化子串校验）
    citation_number: int | None = None  # citation：参考文献编号，须存在于 PDF anchors
    figure_ref: str = ""  # figure：如 "Figure 1"，须存在于 PDF 图区域
    verified: bool = False  # 由校验层填写；模型输入忽略


class Finding(BaseModel):
    """精读结论。anchor 为必填——无锚结论在 reader 层直接丢弃。"""

    statement: str
    kind: FindingKind = "claim"
    anchor: EvidenceAnchor


class DeepReadResult(BaseModel):
    """一篇论文的精读产物。"""

    paper_id: str
    title: str = ""
    summary: str = ""
    method: str = ""
    datasets: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    figures_referenced: list[str] = Field(default_factory=list)
    model: str = ""
    dropped_findings: int = 0  # 因锚点校验失败被丢弃的结论数（诚实性留痕）
