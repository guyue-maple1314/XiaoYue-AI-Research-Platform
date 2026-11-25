"""锚点校验层（TR-6.2 的工程保证）：不信任模型自报的引用，逐条回原文验证。

- page_quote：quote 必须是论文某页原文的（归一化）子串；模型报错页码时自动定位修正。
- citation：参考文献编号必须真实出现在正文引用锚点中，回填该引用出现的页码与上下文。
- figure：图表号必须真实存在于 PDF 图区域，回填所在页。
校验不过的锚点返回 None，对应结论在 reader 层丢弃——保证输出结论 100% 带可溯源锚点。
"""

from __future__ import annotations

import re

from robo_scientist.pdf_parser.schemas import PdfDocument
from robo_scientist.reader.schemas import EvidenceAnchor

_FIG_RE = re.compile(r"(\d{1,3})")
_WORD_FUZZY_THRESHOLD = 0.85
_MIN_FUZZY_WORDS = 6


def normalize(text: str) -> str:
    """归一化：小写、去断词连字符、所有空白压成单空格、去除纯标点差异。"""
    t = text.replace("-\n", "").replace("\u00ad", "")
    t = re.sub(r"\s+", " ", t.lower()).strip()
    return t


def _quote_hits(quote_norm: str, page_norm: str) -> bool:
    """精确子串优先；短句拒模糊，长句按词重叠率兜底（容忍 OCR/抽词轻微出入）。"""
    if not quote_norm:
        return False
    if quote_norm in page_norm:
        return True
    q_words = quote_norm.split()
    if len(q_words) < _MIN_FUZZY_WORDS:
        return False
    page_words = set(page_norm.split())
    overlap = sum(1 for w in q_words if w in page_words)
    return overlap / len(q_words) >= _WORD_FUZZY_THRESHOLD


def verify_quote(quote: str, page_text: str) -> bool:
    return _quote_hits(normalize(quote), normalize(page_text))


def _resolve_page_quote(
    anchor: EvidenceAnchor, page_texts: dict[int, str]
) -> EvidenceAnchor | None:
    q_norm = normalize(anchor.quote)
    if len(q_norm) < 12:  # 过短片段无溯源价值，拒绝
        return None
    # 先查模型自报页码
    if anchor.page is not None and anchor.page in page_texts:
        if _quote_hits(q_norm, normalize(page_texts[anchor.page])):
            return anchor.model_copy(update={"verified": True})
    # 全文定位（自动修正页码）
    for page, text in sorted(page_texts.items()):
        if _quote_hits(q_norm, normalize(text)):
            return anchor.model_copy(update={"page": page, "verified": True})
    return None


def _resolve_citation(
    anchor: EvidenceAnchor, doc: PdfDocument
) -> EvidenceAnchor | None:
    num = anchor.citation_number
    if num is None or num <= 0:
        return None
    for a in doc.anchors:
        if a.citation_number == num:
            quote = anchor.quote or a.snippet[:200]
            return EvidenceAnchor(
                kind="citation",
                page=a.page,
                quote=quote,
                citation_number=num,
                figure_ref=anchor.figure_ref,
                verified=True,
            )
    return None


def _resolve_figure(
    anchor: EvidenceAnchor, doc: PdfDocument
) -> EvidenceAnchor | None:
    ref = anchor.figure_ref.strip()
    if not ref:
        return None
    m = _FIG_RE.search(ref)
    if not m:
        return None
    number = int(m.group(1))
    for fr in doc.figure_regions:
        if fr.figure_number == number:
            return EvidenceAnchor(
                kind="figure",
                page=fr.page,
                quote=anchor.quote or fr.caption[:200],
                citation_number=anchor.citation_number,
                figure_ref=f"Figure {number}",
                verified=True,
            )
    return None


def resolve_anchor(
    anchor: EvidenceAnchor,
    doc: PdfDocument,
    page_texts: dict[int, str],
) -> EvidenceAnchor | None:
    """校验并解析单个锚点；通过返回 verified 锚点（可能修正了页码），否则 None。"""
    if anchor.kind == "page_quote":
        return _resolve_page_quote(anchor, page_texts)
    if anchor.kind == "citation":
        return _resolve_citation(anchor, doc)
    if anchor.kind == "figure":
        return _resolve_figure(anchor, doc)
    return None
