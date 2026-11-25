"""TR-4.1 服务契约：跨源检索→去重粗排→入库→PDF 下载归档→BibTeX 全链路（录制响应）。"""

from __future__ import annotations

import hashlib

import pytest
from tests.mcp_servers.literature.conftest import PDF_BYTES

from mcp_servers.literature.service import LiteratureService
from mcp_servers.literature.sources.unpaywall import UnpaywallError


async def test_search_all_merge_rank_and_store(lit_service: LiteratureService):
    papers = await lit_service.search_all(
        "proximal policy optimization reinforcement learning",
        per_source_limit=5,
    )
    # 三源共 6 条原始结果：PPO（arxiv+s2+crossref 三合一）、TRPO（s2+crossref 合一）、MiniGrid
    assert len(papers) == 3
    ppo = papers[0]
    assert ppo.paper_id == "arxiv:1707.06347"  # 首现 ID 保留
    assert "Proximal Policy Optimization" in ppo.title
    assert ppo.score is not None and ppo.score > 0
    # 跨源字段合并
    assert ppo.doi and ppo.doi.lower() == "10.48550/arxiv.1707.06347"
    assert ppo.pdf_url and "1707.06347" in ppo.pdf_url
    assert ppo.citation_count == 15000  # s2 vs crossref 取大
    assert set(ppo.authors) >= {"John Schulman", "Filip Wolski", "Prafulla Dhariwal"}
    # 粗排：PPO 居首
    titles = [p.title for p in papers]
    assert titles[0].startswith("Proximal")

    # 自动入库
    stored = lit_service.list_library(keyword="proximal")
    assert len(stored) == 1
    assert stored[0].doi and stored[0].citation_count == 15000


async def test_search_single_sources(lit_service: LiteratureService):
    arxiv = await lit_service.search_arxiv("proximal policy optimization", max_results=2)
    assert [p.paper_id for p in arxiv] == ["arxiv:1707.06347", "arxiv:2306.13831"]

    s2 = await lit_service.search_semantic_scholar("policy optimization", min_citations=10000)
    assert {p.paper_id for p in s2} == {"s2:72cd8f40d1a8ec907d9c0c2f8e9b001122334455"}

    cr = await lit_service.search_crossref("proximal policy optimization")
    assert len(cr) == 2 and all(p.source == "crossref" for p in cr)


async def test_fetch_open_pdf_arxiv_and_cache(lit_service: LiteratureService, tmp_path):
    await lit_service.search_arxiv("proximal policy optimization", max_results=2)
    result = await lit_service.fetch_open_pdf("arxiv:1707.06347")
    assert result["cached"] is False
    assert result["sha256"] == hashlib.sha256(PDF_BYTES).hexdigest()
    assert result["num_bytes"] == len(PDF_BYTES)
    assert result["path"].endswith("arxiv_1707.06347.pdf")
    # 库中已登记
    rec = lit_service.library.get_pdf("arxiv:1707.06347")
    assert rec and rec["sha256"] == result["sha256"]

    # 二次获取走缓存，不产生下载
    cached = await lit_service.fetch_open_pdf("arxiv:1707.06347")
    assert cached["cached"] is True
    assert cached["sha256"] == result["sha256"]


async def test_fetch_open_pdf_via_unpaywall_doi(lit_service: LiteratureService):
    result = await lit_service.fetch_open_pdf("doi:10.48550/arxiv.1707.06347")
    assert result["cached"] is False
    assert result["resolved_from"] == "unpaywall"
    assert result["path"].endswith("doi_10.48550_arxiv.1707.06347.pdf")
    assert result["sha256"] == hashlib.sha256(PDF_BYTES).hexdigest()


async def test_unpaywall_requires_email(lit_settings, tmp_path):
    lit_settings.unpaywall_email = ""
    service = LiteratureService(lit_settings)
    with pytest.raises(UnpaywallError, match="email"):
        await service.fetch_open_pdf("doi:10.9999/none")
    await service.aclose()


async def test_bibtex_and_library_management(lit_service: LiteratureService):
    await lit_service.search_all("proximal policy optimization", per_source_limit=5)
    lit_service.set_tag("arxiv:1707.06347", "core")
    lit_service.set_reading_status("arxiv:2306.13831", "read", note="figures extracted")
    assert [p.paper_id for p in lit_service.list_library(tag="core")] == ["arxiv:1707.06347"]
    assert [p.paper_id for p in lit_service.list_library(status="read")] == ["arxiv:2306.13831"]

    tex = lit_service.build_bibtex(["arxiv:1707.06347"])
    assert "@article{" in tex and "Proximal Policy Optimization" in tex
    assert "schulman2017" in tex

    with pytest.raises(KeyError):
        lit_service.build_bibtex(["arxiv:does-not-exist"])
