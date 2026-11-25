"""本地 SQLite 文献库测试。"""

from __future__ import annotations

from mcp_servers.literature.library import LiteratureLibrary
from mcp_servers.literature.schemas import LiteraturePaper


def _p(paper_id: str, title: str, **kw) -> LiteraturePaper:
    return LiteraturePaper(paper_id=paper_id, title=title, source="arxiv", **kw)


def test_upsert_get_and_update(tmp_path):
    lib = LiteratureLibrary(tmp_path / "lib.sqlite3")
    lib.upsert(_p("arxiv:1", "PPO", authors=["John Schulman"], year=2017))
    got = lib.get("arxiv:1")
    assert got is not None and got.title == "PPO" and got.authors == ["John Schulman"]

    # 二次 upsert 更新字段，citation 为空不覆盖已有值
    lib.upsert(_p("arxiv:1", "PPO Algorithms", authors=["John Schulman"], year=2017,
                  venue="arXiv", citation_count=100))
    got = lib.get("arxiv:1")
    assert got.title == "PPO Algorithms"
    assert got.venue == "arXiv"
    assert got.citation_count == 100
    lib.close()


def test_list_filters_keyword_tag_status(tmp_path):
    lib = LiteratureLibrary(tmp_path / "lib.sqlite3")
    lib.upsert_many([
        _p("arxiv:1", "Proximal Policy Optimization Algorithms", abstract="policy gradient"),
        _p("arxiv:2", "MiniGrid Gridworld Environment", abstract="lightweight gridworld"),
        _p("doi:10.1/a", "Trust Region Policy Optimization"),
    ])
    lib.set_tag("arxiv:1", "rl-classic")
    lib.set_status("arxiv:2", "read", note="skimmed figures")

    assert len(lib.list_papers()) == 3
    assert [p.paper_id for p in lib.list_papers(keyword="gridworld")] == ["arxiv:2"]
    assert [p.paper_id for p in lib.list_papers(tag="rl-classic")] == ["arxiv:1"]
    assert [p.paper_id for p in lib.list_papers(status="read")] == ["arxiv:2"]
    # 组合过滤
    rows = lib.list_papers(keyword="policy", tag="rl-classic")
    assert [p.paper_id for p in rows] == ["arxiv:1"]
    lib.close()


def test_pdf_attach_and_retrieve(tmp_path):
    lib = LiteratureLibrary(tmp_path / "lib.sqlite3")
    lib.upsert(_p("arxiv:1", "PPO"))
    assert lib.get_pdf("arxiv:1") is None
    lib.attach_pdf("arxiv:1", str(tmp_path / "a.pdf"), "abc123", 2048)
    rec = lib.get_pdf("arxiv:1")
    assert rec["sha256"] == "abc123" and rec["num_bytes"] == 2048
    # 重新 attach 覆盖
    lib.attach_pdf("arxiv:1", str(tmp_path / "b.pdf"), "def456", 4096)
    assert lib.get_pdf("arxiv:1")["sha256"] == "def456"
    lib.close()
