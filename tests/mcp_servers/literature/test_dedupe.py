"""跨源去重测试。"""

from __future__ import annotations

from mcp_servers.literature.dedupe import canonical_doi, canonical_title, dedupe
from mcp_servers.literature.schemas import LiteraturePaper


def _p(paper_id: str, title: str, **kw) -> LiteraturePaper:
    return LiteraturePaper(paper_id=paper_id, title=title, source=kw.pop("source", "test"), **kw)


def test_doi_case_insensitive_merge():
    a = _p("s2:1", "Proximal Policy Optimization Algorithms", doi="10.48550/arXiv.1707.06347",
           pdf_url=None, abstract="")
    b = _p("doi:10.48550/arxiv.1707.06347", "Proximal Policy Optimization Algorithms",
           doi="10.48550/arxiv.1707.06347", pdf_url="https://x/p.pdf", abstract="body text",
           citation_count=42)
    out = dedupe([a, b])
    assert len(out) == 1
    merged = out[0]
    # 首现保留，空字段被另一源补齐
    assert merged.paper_id == "s2:1"
    assert merged.pdf_url == "https://x/p.pdf"
    assert merged.abstract == "body text"
    assert merged.citation_count == 42


def test_title_fuzzy_merge_without_doi():
    a = _p("arxiv:1", "Proximal Policy Optimization Algorithms", year=2017)
    b = _p("crossref:x", "Proximal Policy Optimization Algorithms.", year=2017, venue="arXiv")
    out = dedupe([a, b])
    assert len(out) == 1
    assert out[0].venue == "arXiv"


def test_distinct_papers_kept():
    a = _p("arxiv:1", "Proximal Policy Optimization Algorithms")
    b = _p("arxiv:2", "Trust Region Policy Optimization")
    out = dedupe([a, b])
    assert {p.paper_id for p in out} == {"arxiv:1", "arxiv:2"}


def test_authors_union_on_merge():
    a = _p("s2:1", "Same Title Here", authors=["John Schulman"], doi="10.1/a")
    b = _p("doi:10.1/a", "Same Title Here", authors=["John Schulman", "Filip Wolski"], doi="10.1/a")
    out = dedupe([a, b])
    assert out[0].authors == ["John Schulman", "Filip Wolski"]


def test_canonical_helpers():
    assert canonical_title("  Deep---RL!!  Survey ") == "deep rl survey"
    assert canonical_doi("https://doi.org/10.1/AbC") == "10.1/abc"
    assert canonical_doi(None) == ""
