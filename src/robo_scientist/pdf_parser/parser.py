"""PDF 结构化解析器（PyMuPDF 1.28+，import pymupdf）。

提取：spans（带字体元信息）、章节（字体启发式）、参考文献、
正文引用编号锚点、图/表区域（含标题定位与渲染裁剪）。
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pymupdf

from robo_scientist.pdf_parser.schemas import (
    Anchor,
    BBox,
    FigureRegion,
    PdfDocument,
    ReferenceEntry,
    Section,
    Span,
    TableRegion,
)

# 编号引用模式：[1]、[1,2]、[1-3]
_CITATION_RE = re.compile(r"\[(\d{1,4}(?:[,-]\d{1,4})*)\]")
# author-year 引用模式：[Sch+15b]、[Schulman et al., 2015]
_AUTHOR_YEAR_RE = re.compile(r"\[([A-Z][A-Za-z'’\-]+(?:\+|\s+et\s+al\.?)?,?\s*\d{2,4}[a-z]?)\]")
# 参考文献条目起始："1. " 或 "[1] " 或 "(1) "  位于 References 章节内
_REF_NUMBER_RE = re.compile(r"^\s*(\[?(\d{1,4})\]?\)?)[\.\)]\s+\S")

_HEADING_HINTS = (
    "abstract", "introduction", "related work", "background", "method", "methods",
    "methodology", "approach", "experiment", "experiments", "evaluation", "results",
    "discussion", "conclusion", "conclusions", "limitations", "references",
    "acknowledgment", "acknowledgments", "appendix", "supplementary",
)


def _to_bbox(rect: pymupdf.Rect, page_index: int) -> BBox:
    return BBox(x0=float(rect.x0), y0=float(rect.y0), x1=float(rect.x1), y1=float(rect.y1), page=page_index)


def _extract_spans(doc: pymupdf.Document) -> list[Span]:
    spans: list[Span] = []
    for page_index in range(doc.page_count):
        page = doc.load_page(page_index)
        blocks = page.get_text("dict")["blocks"]
        for block in blocks:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for sp in line.get("spans", []):
                    text = sp.get("text", "")
                    if not text or not text.strip():
                        continue
                    font_flags = sp.get("flags", 0)
                    spans.append(Span(
                        text=text,
                        page=page_index,
                        bbox=_to_bbox(pymupdf.Rect(sp["bbox"]), page_index),
                        font_name=sp.get("font", ""),
                        font_size=round(sp.get("size", 0), 2),
                        # pymupdf flags: bit 4 = bold(16), bit 2 = italic(4)
                        is_bold=bool(font_flags & 16),
                        is_italic=bool(font_flags & 2),
                    ))
    return spans


def _detect_sections(spans: list[Span]) -> list[Section]:
    """基于字体大小/粗细/短语启发式识别章节标题。

    启发式（稳健跨排版）：
    - 字体显著大于该页中位数 且 (加粗 或 以 heading 关键词开头)
    - 单行不超过 80 字符且不以句点结尾
    - 返回的 section 跨度到下一个 section 之前
    """
    if not spans:
        return []
    # 全局正文字号：取出现最多的字号
    size_counts: dict[float, int] = {}
    for s in spans:
        size_counts[round(s.font_size, 1)] = size_counts.get(round(s.font_size, 1), 0) + 1
    body_size = max(size_counts, key=size_counts.get)

    heading_indices: list[tuple[int, int, str]] = []
    i = 0
    while i < len(spans):
        s = spans[i]
        text = s.text.strip()
        if not text:
            i += 1
            continue
        # 合并同一行的 span 以判断完整标题（span 间补空格防粘连）
        line_text = text
        j = i + 1
        while j < len(spans) and spans[j].page == s.page and abs(spans[j].bbox.y0 - s.bbox.y0) < 3:
            prev = spans[j - 1].text
            joiner = "" if (not prev or prev[-1].isspace() or not spans[j].text) else " "
            if not spans[j].text.startswith((" ", ".", ",", ")", "]")):
                line_text += joiner + spans[j].text
            else:
                line_text += spans[j].text
            j += 1
        line_text = line_text.strip()
        lower = line_text.lower()

        is_heading = False
        if round(s.font_size, 1) > body_size + 1 and len(line_text) <= 120:
            is_heading = True
        elif s.is_bold and any(lower.startswith(h) for h in _HEADING_HINTS):
            is_heading = True
        # 编号标题：1 Introduction / 1.2 Related Work
        elif re.match(r"^\d{1,2}(\.\d{1,2})?\s+[A-Za-z]", line_text) and len(line_text) <= 120:
            is_heading = True

        if is_heading and not line_text.endswith("."):
            # 估算 level：字号越大级别越高
            level = 1 if round(s.font_size, 1) >= body_size + 3 else 2
            heading_indices.append((i, level, line_text))
        i = j

    sections: list[Section] = []
    for idx, (start, level, title) in enumerate(heading_indices):
        end = heading_indices[idx + 1][0] if idx + 1 < len(heading_indices) else len(spans)
        sections.append(Section(level=level, title=title, page=spans[start].page,
                                start_span_index=start, end_span_index=end))
    return sections


def _find_references_section(spans: list[Span], sections: list[Section]) -> tuple[int, int] | None:
    for sec in sections:
        if sec.title.lower().strip().startswith("reference"):
            return sec.start_span_index, sec.end_span_index
    return None


_REF_ENTRY_SPLIT_RE = re.compile(r"(?<!\d)(?P<num>\d{1,3})\.\s+(?=[A-Z\"])")

# 参考文献中常见的缩写，其后面的句号不视为标题切分点
_REF_ABBREVS = (
    "et al", "jr", "sr", "dr", "prof", "mr", "mrs", "ms", "inc", "ltd", "corp",
    "vs", "etc", "e.g", "i.e", "no", "vol", "pp", "fig", "eq",
)


def _parse_references(spans: list[Span], ref_span_range: tuple[int, int] | None) -> list[ReferenceEntry]:
    if not ref_span_range:
        return []
    start, end = ref_span_range
    ref_spans = spans[start:end]
    if not ref_spans:
        return []

    # 拼接全文本，按行展开后用编号正则切分（稳健，与 PyMuPDF span 切分无关）
    raw_text = "".join(s.text for s in ref_spans)
    # 把内部换行规整
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    full = "\n".join(lines)

    # 找出所有编号起始位置
    matches = list(_REF_ENTRY_SPLIT_RE.finditer(full))
    if not matches:
        return []

    entries: list[ReferenceEntry] = []
    ref_page = ref_spans[0].page
    first_bbox = ref_spans[0].bbox
    for idx, m in enumerate(matches):
        number = int(m.group("num"))
        body_start = m.end()
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(full)
        body = full[body_start:body_end].strip()
        # 清洗：去掉残留换行
        body = re.sub(r"\s+", " ", body).strip()
        year_match = re.search(r"\b(19|20)\d{2}\b", body)
        year = int(year_match.group()) if year_match else None
        # 标题启发：作者段以缩写或句号结尾，跳过作者段取标题句
        title = ""
        if body:
            tokens = re.split(r"(\.\s+)", body)
            buffer = ""
            for i in range(0, len(tokens), 2):
                seg = tokens[i]
                sep = tokens[i + 1] if i + 1 < len(tokens) else ""
                buffer += seg
                if not sep:
                    break
                lower = seg.strip().lower()
                if any(lower.endswith(a) for a in _REF_ABBREVS):
                    buffer += sep
                    continue
                title = buffer.strip()
                break
            if not title:
                title = body[:200]
        raw_entry = f"{number}. {body}"
        entries.append(ReferenceEntry(
            number=number, title=title, raw=raw_entry, page=ref_page,
            bbox=first_bbox, year=year,
        ))
    return entries


def _extract_anchors(spans: list[Span]) -> list[Anchor]:
    """扫描正文引用：数字编号 [1]/[1,2] 与 author-year [Sch+15b]，记录位置与上下文。"""
    anchors: list[Anchor] = []
    for span in spans:
        matches = list(_CITATION_RE.finditer(span.text)) + list(_AUTHOR_YEAR_RE.finditer(span.text))
        for m in matches:
            label = m.group(1)
            ctx = span.text[max(0, m.start() - 60): m.start()] + " " + span.text[m.end(): m.end() + 60]
            ctx = " ".join(ctx.split())
            if re.fullmatch(r"\d{1,4}(?:[,-]\d{1,4})*", label):
                # 纯数字/列表/区间：[1]、[2,3]、[1-4] 展开为多个数字锚点
                nums: list[int] = []
                for part in label.split(","):
                    if "-" in part:
                        lo, hi = part.split("-", 1)
                        nums.extend(range(int(lo), int(hi) + 1))
                    else:
                        nums.append(int(part))
                for num in nums:
                    anchors.append(Anchor(
                        citation_number=num,
                        page=span.page,
                        bbox=span.bbox,
                        snippet=ctx.strip(),
                    ))
            else:
                # author-year 锚点：citation_number 置 0，编号信息存 snippet 前缀
                anchors.append(Anchor(
                    citation_number=0,
                    page=span.page,
                    bbox=span.bbox,
                    snippet=f"[{label}] {ctx.strip()}",
                ))
    return anchors


def _extract_figure_and_table_regions(doc: pymupdf.Document, spans: list[Span]) -> tuple[list[FigureRegion], list[TableRegion]]:
    figures: list[FigureRegion] = []
    tables: list[TableRegion] = []

    # caption 检测用行级文本（span 常把 "Figure" 与 "1:" 拆开）；编号后须跟 ./: 排除正文句
    caption_re = re.compile(r"^(Figure|Fig\.|Table)\s*(\d{1,3})\s*[.:]", re.IGNORECASE)
    captions: list[tuple[str, int, Span]] = []  # (kind, number, caption首span)
    for page_index in range(doc.page_count):
        page = doc.load_page(page_index)
        for block in page.get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                line_spans = line.get("spans", [])
                if not line_spans:
                    continue
                joined = "".join(sp.get("text", "") for sp in line_spans).strip()
                m = caption_re.match(joined)
                if not m:
                    continue
                first = line_spans[0]
                kind = "figure" if m.group(1).lower().startswith("fig") else "table"
                captions.append((kind, int(m.group(2)), Span(
                    text=joined,
                    page=page_index,
                    bbox=_to_bbox(pymupdf.Rect(line["bbox"]), page_index),
                    font_name=first.get("font", ""),
                    font_size=round(first.get("size", 0), 2),
                )))

    used_regions: set[tuple[int, float, float, float, float]] = set()

    def _candidates(page: pymupdf.Page) -> list[pymupdf.Rect]:
        """候选内容区域 = raster 图 bbox + 矢量绘图聚类（学术图表多为矢量）。"""
        rects: list[pymupdf.Rect] = []
        for img in page.get_image_info(xrefs=True):
            rects.append(pymupdf.Rect(img["bbox"]))
        try:
            rects.extend(page.cluster_drawings())
        except Exception:  # noqa: BLE001 - 旧版无此 API 时退化为仅 raster
            pass
        return rects

    for kind, number, cap_span in captions:
        page_index = cap_span.page
        page = doc.load_page(page_index)
        cy = cap_span.bbox.y0
        chosen: pymupdf.Rect | None = None
        chosen_dist = float("inf")
        for rect in _candidates(page):
            # 排除已被更近 caption 认领的区域；过滤页面尺度过大或过小的聚类
            key = (page_index, round(rect.x0, 1), round(rect.y0, 1),
                   round(rect.x1, 1), round(rect.y1, 1))
            if key in used_regions:
                continue
            if rect.width < 40 or rect.height < 40:
                continue
            if rect.width > page.rect.width * 0.98 and rect.height > page.rect.height * 0.98:
                continue
            # 标题在图下方（图底边到标题顶）或上方（标题底到图顶）
            dist = min(abs(rect.y1 - cy), abs(rect.y0 - cy))
            # 标题与区域水平范围应有交集
            if rect.x1 < cap_span.bbox.x0 - 20 or rect.x0 > cap_span.bbox.x1 + 200:
                continue
            if dist < chosen_dist:
                chosen_dist = dist
                chosen = rect
        if chosen is None:
            continue
        # 图表主体通常在标题上方；若聚类底边离标题过远且高于标题 500pt 以上则疑似误配
        used_regions.add((page_index, round(chosen.x0, 1), round(chosen.y0, 1),
                          round(chosen.x1, 1), round(chosen.y1, 1)))
        if kind == "figure":
            figures.append(FigureRegion(
                page=page_index, bbox=_to_bbox(chosen, page_index),
                caption=cap_span.text.strip(), figure_number=number,
            ))
        else:
            tables.append(TableRegion(
                page=page_index, bbox=_to_bbox(chosen, page_index),
                caption=cap_span.text.strip(), table_number=number,
            ))
    figures.sort(key=lambda f: (f.page, f.figure_number or 0))
    tables.sort(key=lambda t: (t.page, t.table_number or 0))
    return figures, tables


def parse_pdf(path_or_bytes: str | Path | bytes) -> PdfDocument:
    """解析 PDF 文件路径或字节，返回结构化 PdfDocument。"""
    if isinstance(path_or_bytes, (str, Path)):
        doc = pymupdf.open(str(path_or_bytes))
    else:
        doc = pymupdf.open(stream=io.BytesIO(path_or_bytes), filetype="pdf")

    spans = _extract_spans(doc)
    text_pages = [doc.load_page(i).get_text() for i in range(doc.page_count)]
    full_text = "\n".join(text_pages)

    sections = _detect_sections(spans)
    ref_range = _find_references_section(spans, sections)
    references = _parse_references(spans, ref_range)
    anchors = _extract_anchors(spans)
    figures, tables = _extract_figure_and_table_regions(doc, spans)

    return PdfDocument(
        num_pages=doc.page_count,
        text=full_text,
        spans=spans,
        sections=sections,
        references=references,
        figure_regions=figures,
        table_regions=tables,
        anchors=anchors,
    )


def render_region(doc_or_path: str | Path | bytes, bbox: BBox, dpi: int = 200) -> bytes:
    """裁剪 PDF 区域为 PNG 字节（供 InternVL 抽数）。"""
    if isinstance(doc_or_path, (str, Path)):
        doc = pymupdf.open(str(doc_or_path))
    else:
        doc = pymupdf.open(stream=io.BytesIO(doc_or_path), filetype="pdf")
    page = doc.load_page(bbox.page)
    rect = pymupdf.Rect(bbox.x0, bbox.y0, bbox.x1, bbox.y1)
    pix = page.get_pixmap(clip=rect, dpi=dpi)
    return pix.tobytes("png")
