"""解析器契约测试（录制 fixture，离线）。"""

from __future__ import annotations

import json
from pathlib import Path

from mcp_servers.literature.sources.arxiv import parse_arxiv_atom
from mcp_servers.literature.sources.crossref import parse_crossref
from mcp_servers.literature.sources.semantic_scholar import parse_s2
from mcp_servers.literature.sources.unpaywall import parse_oa_location

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_arxiv_atom():
    papers = parse_arxiv_atom((FIXTURES / "arxiv_sample.xml").read_text(encoding="utf-8"))
    assert len(papers) == 2
    ppo = papers[0]
    assert ppo.paper_id == "arxiv:1707.06347"  # 版本号 v2 被剥离
    assert ppo.title == "Proximal Policy Optimization Algorithms"
    assert ppo.year == 2017
    assert ppo.authors == ["John Schulman", "Filip Wolski", "Prafulla Dhariwal"]
    assert "policy gradient" in ppo.abstract
    assert ppo.pdf_url and "1707.06347" in ppo.pdf_url
    assert ppo.url.endswith("1707.06347")
    assert ppo.source == "arxiv"
    assert papers[1].paper_id == "arxiv:2306.13831"
    assert papers[1].year == 2023


def test_parse_semantic_scholar():
    payload = json.loads((FIXTURES / "s2_sample.json").read_text(encoding="utf-8"))
    papers = parse_s2(payload)
    assert len(papers) == 2
    ppo = papers[0]
    assert ppo.paper_id.startswith("s2:")
    assert ppo.doi == "10.48550/arXiv.1707.06347"
    assert ppo.citation_count == 15000
    assert ppo.pdf_url == "https://arxiv.org/pdf/1707.06347"
    assert ppo.venue == "arXiv"
    assert ppo.year == 2017
    # openAccessPdf=null 不崩
    assert papers[1].pdf_url is None


def test_parse_crossref_jats_abstract():
    payload = json.loads((FIXTURES / "crossref_sample.json").read_text(encoding="utf-8"))
    papers = parse_crossref(payload)
    assert len(papers) == 2
    ppo = papers[0]
    assert ppo.paper_id == "doi:10.48550/arxiv.1707.06347"
    assert ppo.doi == "10.48550/arxiv.1707.06347"
    assert "<jats" not in ppo.abstract and "policy gradient" in ppo.abstract
    assert ppo.authors[0] == "John Schulman"
    assert ppo.year == 2017
    assert ppo.citation_count == 42
    # issued 缺省时回退 created/published-print
    assert papers[1].year == 2015


def test_parse_unpaywall_best_location():
    payload = json.loads((FIXTURES / "unpaywall_sample.json").read_text(encoding="utf-8"))
    info = parse_oa_location(payload)
    assert info["is_oa"] is True
    assert info["pdf_url"] == "https://arxiv.org/pdf/1707.06347"
    assert info["license"] == "CC-BY-4.0"
    assert info["host_type"] == "repository"


def test_parse_unpaywall_no_oa():
    info = parse_oa_location({"is_oa": False, "best_oa_location": None, "oa_locations": []})
    assert info["pdf_url"] is None
    assert info["is_oa"] is False


def test_parse_arxiv_empty_feed():
    xml = (
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<title>empty</title><id>x</id><updated>2026-01-01</updated></feed>"
    )
    assert parse_arxiv_atom(xml) == []


def test_parse_crossref_empty_items():
    # 宽容解析：空列表或缺 message 均返回空，不抛异常
    assert parse_crossref({"message": {"items": []}}) == []
    assert parse_crossref({}) == []
    assert parse_crossref({"message": {}}) == []
