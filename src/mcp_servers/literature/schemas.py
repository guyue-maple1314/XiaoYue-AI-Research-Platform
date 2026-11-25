"""文献 MCP 统一数据契约（跨数据源归一化）。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class LiteraturePaper(BaseModel):
    # 全局规范 ID：arxiv:1707.06347 / doi:10.xxx / s2:<paperId>
    paper_id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    abstract: str = ""
    url: str = ""
    pdf_url: str | None = None
    doi: str | None = None
    venue: str | None = None
    citation_count: int | None = None
    source: str  # arxiv | semantic_scholar | crossref
    keywords: list[str] = Field(default_factory=list)
    score: float | None = None
