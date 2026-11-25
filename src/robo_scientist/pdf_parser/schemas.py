"""PDF 解析数据契约：证据锚点是 TR-6.2 的关键——每条结论可溯源到页码+原文片段。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BBox(BaseModel):
    """PDF 坐标（pt，原点左上）。"""

    x0: float
    y0: float
    x1: float
    y1: float
    page: int  # 0-based


class Span(BaseModel):
    text: str
    page: int
    bbox: BBox
    font_name: str = ""
    font_size: float = 0.0
    is_bold: bool = False
    is_italic: bool = False


class Section(BaseModel):
    """论文章节。"""

    level: int  # 1=一级（Abstract/Introduction），2=二级，...
    title: str
    page: int
    start_span_index: int  # 指向 spans 中该章节起始
    end_span_index: int  # 半开区间


class ReferenceEntry(BaseModel):
    """参考文献条目。"""

    number: int  # 文献编号，从 1 起
    title: str = ""
    authors: str = ""
    venue: str = ""
    year: int | None = None
    raw: str  # 原始文本
    page: int
    bbox: BBox


class FigureRegion(BaseModel):
    """图（含图表/示意图）的区域元数据，供 InternVL 抽数流水线使用。"""

    page: int
    bbox: BBox
    caption: str = ""
    figure_number: int | None = None
    image_path: str | None = None  # 裁剪后落地路径
    extraction: dict[str, Any] | None = None  # InternVL 抽数结果（T6 后半段填）


class TableRegion(BaseModel):
    table_number: int | None = None
    caption: str = ""
    page: int
    bbox: BBox
    image_path: str | None = None


class Anchor(BaseModel):
    """证据锚点：引用编号 → 页码 + 原文片段。"""

    citation_number: int
    page: int
    bbox: BBox
    snippet: str  # 引用出现的上下文片段（前后约 60 字符）


class PdfDocument(BaseModel):
    """结构化 PDF。"""

    num_pages: int
    text: str  # 全文（按页拼接，保留换行）
    spans: list[Span] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    references: list[ReferenceEntry] = Field(default_factory=list)
    figure_regions: list[FigureRegion] = Field(default_factory=list)
    table_regions: list[TableRegion] = Field(default_factory=list)
    anchors: list[Anchor] = Field(default_factory=list)  # 正文引用编号的位置

    def section_text(self, section: Section) -> str:
        return " ".join(s.text for s in self.spans[section.start_span_index : section.end_span_index])
