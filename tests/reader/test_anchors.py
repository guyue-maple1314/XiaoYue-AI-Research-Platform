"""锚点校验层测试：quote 子串校验/页码自动修正、引用编号、图表号三类锚点。"""

from __future__ import annotations

from robo_scientist.pdf_parser import parse_pdf
from robo_scientist.reader.anchors import resolve_anchor, verify_quote
from robo_scientist.reader.reader import build_page_texts
from robo_scientist.reader.schemas import EvidenceAnchor


def _ctx(sample_pdf):
    doc = parse_pdf(sample_pdf)
    return doc, build_page_texts(doc)


def test_page_quote_exact_hit(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    a = EvidenceAnchor(
        kind="page_quote",
        page=0,
        quote="The clipped surrogate objective is the core contribution",
    )
    out = resolve_anchor(a, doc, page_texts)
    assert out is not None and out.verified and out.page == 0


def test_page_quote_wrong_page_auto_corrected(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    # 正文仅在第 0 页出现的片段，模型错报 page=1
    a = EvidenceAnchor(
        kind="page_quote",
        page=1,
        quote="uses a KL constraint",
    )
    out = resolve_anchor(a, doc, page_texts)
    assert out is not None and out.verified and out.page == 0


def test_page_quote_case_and_space_insensitive(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    assert verify_quote("  the   CLIPPED surrogate ", page_texts[0]) is True
    a = EvidenceAnchor(kind="page_quote", page=0, quote="the   clipped surrogate objective is the")
    out = resolve_anchor(a, doc, page_texts)
    assert out is not None and out.verified


def test_page_quote_fabricated_rejected(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    a = EvidenceAnchor(
        kind="page_quote",
        page=0,
        quote="This sentence does not exist anywhere in the paper at all",
    )
    assert resolve_anchor(a, doc, page_texts) is None


def test_page_quote_too_short_rejected(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    a = EvidenceAnchor(kind="page_quote", page=0, quote="PPO")
    assert resolve_anchor(a, doc, page_texts) is None


def test_citation_existing(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    a = EvidenceAnchor(kind="citation", citation_number=2)
    out = resolve_anchor(a, doc, page_texts)
    assert out is not None and out.verified and out.page == 0 and out.citation_number == 2
    assert "[2" in out.quote or "surrogate" in out.quote.lower()


def test_citation_missing_rejected(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    assert resolve_anchor(EvidenceAnchor(kind="citation", citation_number=999), doc, page_texts) is None
    assert resolve_anchor(EvidenceAnchor(kind="citation", citation_number=None), doc, page_texts) is None


def test_figure_existing(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    a = EvidenceAnchor(kind="figure", figure_ref="Figure 1")
    out = resolve_anchor(a, doc, page_texts)
    assert out is not None and out.verified and out.page == 0
    assert out.figure_ref == "Figure 1" and "Training curves" in out.quote


def test_figure_missing_rejected(sample_pdf):
    doc, page_texts = _ctx(sample_pdf)
    assert resolve_anchor(EvidenceAnchor(kind="figure", figure_ref="Figure 9"), doc, page_texts) is None
    assert resolve_anchor(EvidenceAnchor(kind="figure", figure_ref=""), doc, page_texts) is None
