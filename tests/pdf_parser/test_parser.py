"""TR-6.2 基础：PDF 结构化解析（章节/参考文献/引用锚点/图表区域）。"""

from __future__ import annotations

from pathlib import Path

from robo_scientist.pdf_parser import parse_pdf
from robo_scientist.pdf_parser.parser import render_region


def test_parse_pages_and_text(sample_pdf: Path):
    doc = parse_pdf(sample_pdf)
    assert doc.num_pages == 2
    assert "Proximal Policy Optimization" in doc.text
    assert "References" in doc.text


def test_sections_detected(sample_pdf: Path):
    doc = parse_pdf(sample_pdf)
    titles = {s.title for s in doc.sections}
    assert "Abstract" in titles
    assert "1 Introduction" in titles
    assert "2 Method" in titles
    assert any("reference" in t.lower() for t in titles)
    # 章节 span 区间递增
    for i in range(1, len(doc.sections)):
        assert doc.sections[i].start_span_index >= doc.sections[i - 1].end_span_index
    # section_text 可工作
    intro = next(s for s in doc.sections if s.title == "1 Introduction")
    assert "Reinforcement learning" in doc.section_text(intro)


def test_references_parsed(sample_pdf: Path):
    doc = parse_pdf(sample_pdf)
    assert len(doc.references) == 4
    numbers = [r.number for r in doc.references]
    assert numbers == [1, 2, 3, 4]
    # 标题非空、年份提取
    ref1 = doc.references[0]
    assert "Proximal" in ref1.title
    assert ref1.year == 2017
    assert ref1.page == 1
    assert ref1.bbox is not None


def test_citation_anchors_extracted(sample_pdf: Path):
    doc = parse_pdf(sample_pdf)
    # 正文中引用：[1],[2,3],[4]
    cited = {a.citation_number for a in doc.anchors}
    assert {1, 2, 3, 4} <= cited
    # 每条锚点都有页码+片段
    for a in doc.anchors:
        assert a.page in (0, 1)
        assert len(a.snippet) > 0
        assert a.bbox.x0 >= 0


def test_figure_and_table_regions(sample_pdf: Path):
    doc = parse_pdf(sample_pdf)
    assert len(doc.figure_regions) == 1
    assert doc.figure_regions[0].figure_number == 1
    assert "Training curves" in doc.figure_regions[0].caption
    assert doc.figure_regions[0].page == 0
    assert doc.figure_regions[0].bbox.y0 > 0

    assert len(doc.table_regions) == 1
    assert doc.table_regions[0].table_number == 1
    assert "Comparison" in doc.table_regions[0].caption


def test_render_region_produces_png(sample_pdf: Path):
    doc = parse_pdf(sample_pdf)
    fig = doc.figure_regions[0]
    png = render_region(sample_pdf, fig.bbox, dpi=100)
    assert png.startswith(b"\x89PNG")
    assert len(png) > 100


def test_parse_from_bytes(sample_pdf: Path):
    data = sample_pdf.read_bytes()
    doc = parse_pdf(data)
    assert doc.num_pages == 2
    assert len(doc.references) == 4


def test_empty_pdf_robust(tmp_path: Path):
    import pymupdf

    doc = pymupdf.open()
    doc.new_page()
    path = tmp_path / "empty.pdf"
    doc.save(str(path))
    doc.close()
    parsed = parse_pdf(path)
    assert parsed.num_pages == 1
    assert parsed.sections == []
    assert parsed.references == []
