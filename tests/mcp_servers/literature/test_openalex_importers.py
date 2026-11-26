"""OpenAlex 解析与题录导入（RIS / BibTeX）契约测试（纯离线）。"""

from __future__ import annotations

import pytest

from mcp_servers.literature.importers import detect_and_parse, parse_bibtex, parse_ris
from mcp_servers.literature.schemas import LiteraturePaper
from mcp_servers.literature.service import DEFAULT_SOURCES, cap_per_source
from mcp_servers.literature.sources.openalex import (
    _abstract_from_inverted_index,
    parse_openalex,
)

OPENALEX_PAYLOAD = {
    "results": [
        {
            "id": "https://openalex.org/W2741809807",
            "doi": "https://doi.org/10.1038/S41586-020-2649-2",
            "title": "A Test Paper on Robot Navigation",
            "type": "article",
            "publication_year": 2020,
            "cited_by_count": 42,
            "abstract_inverted_index": {
                "We": [0],
                "propose": [1],
                "a": [2],
                "method": [3],
                "for": [4],
                "robots": [5],
            },
            "authorships": [
                {"author": {"display_name": "Alice Smith"}},
                {"author": {"display_name": "Bob Lee"}},
            ],
            "primary_location": {
                "landing_page_url": "https://example.org/paper",
                "pdf_url": "https://example.org/paper.pdf",
                "source": {"display_name": "Nature"},
            },
            "best_oa_location": {"pdf_url": None},
        },
        # 非学术类型应被过滤
        {
            "id": "https://openalex.org/W999",
            "title": "Some Dataset",
            "type": "dataset",
            "authorships": [],
        },
        # 无 DOI 的预印本：落 openalex: 前缀 ID，无 PDF 链接
        {
            "id": "https://openalex.org/W1000",
            "doi": None,
            "title": "Preprint Without DOI",
            "type": "preprint",
            "publication_year": 2019,
            "authorships": [],
            "primary_location": {},
            "best_oa_location": None,
        },
    ]
}


def test_parse_openalex_fields_and_inverted_abstract():
    papers = parse_openalex(OPENALEX_PAYLOAD)
    assert len(papers) == 2  # dataset 被类型过滤
    p = papers[0]
    assert p.paper_id == "doi:10.1038/s41586-020-2649-2"  # DOI 剥前缀且小写
    assert p.doi == "10.1038/S41586-020-2649-2"
    assert p.abstract == "We propose a method for robots"
    assert p.authors == ["Alice Smith", "Bob Lee"]
    assert p.year == 2020 and p.citation_count == 42
    assert p.venue == "Nature"
    assert p.pdf_url == "https://example.org/paper.pdf"
    assert p.url == "https://example.org/paper"
    assert p.source == "openalex"


def test_parse_openalex_without_doi_uses_openalex_id():
    p = parse_openalex(OPENALEX_PAYLOAD)[1]
    assert p.paper_id == "openalex:W1000"
    assert p.doi is None
    assert p.pdf_url is None
    assert p.url == "https://openalex.org/W1000"


def test_abstract_from_inverted_index_empty():
    assert _abstract_from_inverted_index(None) == ""
    assert _abstract_from_inverted_index({}) == ""
    # 位置空洞用空格补齐，不抛异常
    assert _abstract_from_inverted_index({"a": [0], "c": [2]}) == "a c"


RIS_TEXT = """TY  - JOUR
TI  - 基于深度强化学习的机器人导航方法
AU  - 张三
AU  - 李四
PY  - 2021
JO  - 自动化学报
AB  - 本文提出一种新的机器人导航方法，
  并在仿真环境中验证了有效性。
DO  - 10.1234/ABC.2021.001
UR  - https://example.org/cn-paper
SP  - 1
EP  - 12
ER  - 
"""


def test_parse_ris_chinese_and_multi_author():
    papers = parse_ris(RIS_TEXT)
    assert len(papers) == 1
    p = papers[0]
    assert p.paper_id == "doi:10.1234/abc.2021.001"
    assert p.title == "基于深度强化学习的机器人导航方法"
    assert p.authors == ["张三", "李四"]
    assert p.year == 2021
    assert p.venue and "自动化学报" in p.venue
    assert "仿真环境" in p.abstract  # 续行并入摘要
    assert p.source == "import:ris"


def test_parse_ris_without_doi_uses_title_hash():
    text = "TY  - JOUR\nTI  - A Paper Without DOI\nAU  - Doe, John\nPY  - 2018\nER  - \n"
    papers = parse_ris(text)
    assert papers[0].paper_id.startswith("ris:")
    assert papers[0].authors == ["John Doe"]  # Last, First 规整


BIBTEX_TEXT = """
@article{smith2017ppo,
  title = {Proximal Policy {Optimization} Algorithms},
  author = {Schulman, John and Wolski, Filip},
  year = {2017},
  journal = {arXiv preprint},
  doi = {10.48550/arXiv.1707.06347},
  url = {https://arxiv.org/abs/1707.06347},
  abstract = {We propose PPO.},
}
"""


def test_parse_bibtex_nested_braces_and_authors():
    papers = parse_bibtex(BIBTEX_TEXT)
    assert len(papers) == 1
    p = papers[0]
    assert p.paper_id == "doi:10.48550/arxiv.1707.06347"
    assert p.title == "Proximal Policy Optimization Algorithms"
    assert p.authors == ["John Schulman", "Filip Wolski"]
    assert p.year == 2017 and p.venue == "arXiv preprint"
    assert p.source == "import:bibtex"


def test_parse_bibtex_without_doi_uses_citekey():
    text = '@article{zhang2022,\n title = {中文标题},\n author = {张, 三},\n year = 2022\n}\n'
    p = parse_bibtex(text)[0]
    assert p.paper_id == "bib:zhang2022"
    assert p.title == "中文标题"
    assert p.authors == ["三 张"]  # 姓, 名 -> 名 姓


def test_detect_and_parse_dispatch():
    fmt, papers = detect_and_parse(RIS_TEXT)
    assert fmt == "ris" and len(papers) == 1
    fmt, papers = detect_and_parse(BIBTEX_TEXT)
    assert fmt == "bibtex" and len(papers) == 1
    with pytest.raises(ValueError, match="无法识别"):
        detect_and_parse("这不是题录")


def _paper(pid: str, source: str, score: float) -> LiteraturePaper:
    return LiteraturePaper(paper_id=pid, title=pid, source=source, score=score)


def test_cap_per_source_limits_each_source():
    papers = (
        [_paper(f"arxiv:{i}", "arxiv", 10 - i) for i in range(6)]
        + [_paper(f"openalex:{i}", "openalex", 5 - i) for i in range(3)]
        + [_paper(f"crossref:{i}", "crossref", 1 - i) for i in range(2)]
    )
    kept = cap_per_source(papers, 3)
    sources = [p.source for p in kept]
    assert sources.count("arxiv") == 3
    assert sources.count("openalex") == 3
    assert sources.count("crossref") == 2
    # 保持原有相对顺序
    assert [p.paper_id for p in kept[:3]] == ["arxiv:0", "arxiv:1", "arxiv:2"]


def test_cap_per_source_zero_keeps_all():
    papers = [_paper(f"arxiv:{i}", "arxiv", 0.0) for i in range(4)]
    assert len(cap_per_source(papers, 0)) == 4


def test_default_sources_openalex_first():
    assert DEFAULT_SOURCES[0] == "openalex"
    assert set(DEFAULT_SOURCES) == {"openalex", "arxiv", "crossref", "semantic_scholar"}


async def test_search_all_applies_per_source_cap(lit_service):
    """per_source_cap=1 时 arXiv 不会霸屏，多源结果都能留下。"""
    papers = await lit_service.search_all(
        "proximal policy optimization", per_source_limit=5, per_source_cap=1
    )
    assert len(papers) == 2
    assert {p.source for p in papers} == {"arxiv", "semantic_scholar"}


def test_import_records_via_service(lit_service):
    result = lit_service.import_records(RIS_TEXT)
    assert result["format"] == "ris"
    assert result["imported"] == 1
    assert result["papers"][0]["source"] == "import:ris"
    hits = lit_service.list_library(keyword="机器人")
    assert any(p.paper_id == "doi:10.1234/abc.2021.001" for p in hits)
