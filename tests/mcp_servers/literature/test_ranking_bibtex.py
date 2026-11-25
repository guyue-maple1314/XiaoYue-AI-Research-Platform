"""粗排与 BibTeX 测试。"""

from __future__ import annotations

from mcp_servers.literature.bibtex import build_bibtex
from mcp_servers.literature.ranking import rank
from mcp_servers.literature.schemas import LiteraturePaper


def _p(paper_id: str, title: str, **kw) -> LiteraturePaper:
    return LiteraturePaper(paper_id=paper_id, title=title, source="test", **kw)


def test_rank_title_hits_and_citations():
    ppo = _p("a", "Proximal Policy Optimization Algorithms", abstract="reinforcement learning",
             year=2017, citation_count=15000)
    trpo = _p("b", "Trust Region Policy Optimization", abstract="monotonic improvement guarantee",
              year=2015, citation_count=8000)
    other = _p("c", "Image Classification with Convolutional Networks", year=2012,
               citation_count=50000)
    out = rank([trpo, other, ppo], "proximal policy optimization reinforcement learning")
    assert out[0].paper_id == "a"  # PPO 标题+摘要命中最多
    assert out[0].score > out[1].score
    assert all(p.score is not None for p in out)


def test_rank_empty_terms_still_orders_by_popularity():
    a = _p("a", "Old Obscure Paper", year=2001, citation_count=0)
    b = _p("b", "Recent Famous Paper", year=2024, citation_count=5000)
    out = rank([a, b], "")
    assert out[0].paper_id == "b"


def test_bibtex_entry_fields_and_escaping():
    p = _p(
        "doi:10.1/x",
        "Benchmarks & Results: A_{B} 100% Study",
        authors=["Jane Doe", "Wei Wang"],
        year=2024,
        venue="Nature Machine Intelligence",
        doi="10.1/x",
        url="https://doi.org/10.1/x",
    )
    tex = build_bibtex([p])
    assert tex.startswith("@article{doe2024")
    assert "title = {Benchmarks \\& Results: A\\_\\{B\\} 100\\% Study}" in tex
    assert "author = {Jane Doe and Wei Wang}" in tex
    assert "doi = {10.1/x}" in tex
    assert "journal = {Nature Machine Intelligence}" in tex


def test_bibtex_unique_keys():
    p1 = _p("a", "Learning to Walk Fast", authors=["Jane Doe"], year=2024)
    p2 = _p("b", "Learning to Walk Far", authors=["Jane Doe"], year=2024)
    tex = build_bibtex([p1, p2])
    # 同作者同年同首词时 citekey 加后缀去重
    assert tex.count("@article{") == 2
    keys = [line.split("{")[1].split(",")[0] for line in tex.splitlines() if line.startswith("@article{")]
    assert len(set(keys)) == 2
