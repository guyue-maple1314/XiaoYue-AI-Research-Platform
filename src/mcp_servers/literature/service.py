"""文献检索聚合服务（MCP 工具薄包装背后的业务层，可独立测试/复用）。"""

from __future__ import annotations

from pathlib import Path

from mcp_servers.literature import bibtex as bibtex_mod
from mcp_servers.literature.dedupe import dedupe
from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.library import LiteratureLibrary
from mcp_servers.literature.pdf import download_pdf
from mcp_servers.literature.ranking import rank
from mcp_servers.literature.schemas import LiteraturePaper
from mcp_servers.literature.sources import arxiv as arxiv_src
from mcp_servers.literature.sources import crossref as crossref_src
from mcp_servers.literature.sources import semantic_scholar as s2_src
from mcp_servers.literature.sources import unpaywall as oa_src
from robo_scientist.config import Settings, get_settings

DEFAULT_SOURCES = ("arxiv", "semantic_scholar", "crossref")


class LiteratureService:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http: LiteratureHTTPClient | None = None,
        library: LiteratureLibrary | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.http = http or LiteratureHTTPClient(
            self.settings.literature_user_agent,
            timeout=self.settings.literature_http_timeout_sec,
        )
        self.library = library or LiteratureLibrary(
            Path(self.settings.robo_data_dir) / "library.sqlite3"
        )
        self._owns_http = http is None
        self.pdf_dir = Path(self.settings.robo_data_dir) / "papers"

    # ---------- 检索 ----------
    async def search_arxiv(
        self,
        query: str,
        *,
        year_from: int | None = None,
        year_to: int | None = None,
        max_results: int = 10,
        auto_store: bool = True,
    ) -> list[LiteraturePaper]:
        papers = await arxiv_src.search_arxiv(
            self.http, query, year_from=year_from, year_to=year_to, max_results=max_results
        )
        papers = rank(papers, query)
        if auto_store:
            self.library.upsert_many(papers)
        return papers

    async def search_semantic_scholar(
        self,
        query: str,
        *,
        year_from: int | None = None,
        year_to: int | None = None,
        min_citations: int | None = None,
        limit: int = 10,
        auto_store: bool = True,
    ) -> list[LiteraturePaper]:
        papers = await s2_src.search_semantic_scholar(
            self.http,
            query,
            year_from=year_from,
            year_to=year_to,
            min_citations=min_citations,
            limit=limit,
            api_key=self.settings.semantic_scholar_api_key,
        )
        papers = rank(papers, query)
        if auto_store:
            self.library.upsert_many(papers)
        return papers

    async def search_crossref(
        self,
        query: str,
        *,
        year_from: int | None = None,
        year_to: int | None = None,
        rows: int = 10,
        auto_store: bool = True,
    ) -> list[LiteraturePaper]:
        papers = await crossref_src.search_crossref(
            self.http, query, year_from=year_from, year_to=year_to, rows=rows
        )
        papers = rank(papers, query)
        if auto_store:
            self.library.upsert_many(papers)
        return papers

    async def search_all(
        self,
        query: str,
        *,
        sources: tuple[str, ...] = DEFAULT_SOURCES,
        year_from: int | None = None,
        year_to: int | None = None,
        per_source_limit: int = 8,
        min_citations: int | None = None,
        auto_store: bool = True,
    ) -> list[LiteraturePaper]:
        collected: list[LiteraturePaper] = []
        errors: list[str] = []
        # 源级异常隔离：单源失败（限流/超时）不影响其它源的结果
        if "arxiv" in sources:
            try:
                collected += await arxiv_src.search_arxiv(
                    self.http,
                    query,
                    year_from=year_from,
                    year_to=year_to,
                    max_results=per_source_limit,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"arxiv: {type(exc).__name__}: {exc}")
        if "semantic_scholar" in sources:
            try:
                collected += await s2_src.search_semantic_scholar(
                    self.http,
                    query,
                    year_from=year_from,
                    year_to=year_to,
                    min_citations=min_citations,
                    limit=per_source_limit,
                    api_key=self.settings.semantic_scholar_api_key,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"semantic_scholar: {type(exc).__name__}: {exc}")
        if "crossref" in sources:
            try:
                collected += await crossref_src.search_crossref(
                    self.http, query, year_from=year_from, year_to=year_to, rows=per_source_limit
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"crossref: {type(exc).__name__}: {exc}")
        self.last_source_errors = errors
        merged = rank(dedupe(collected), query)
        if auto_store:
            self.library.upsert_many(merged)
        return merged

    # ---------- PDF 归档 ----------
    async def fetch_open_pdf(self, paper_id: str) -> dict:
        existing = self.library.get_pdf(paper_id)
        if existing:
            return {"cached": True, **existing}

        paper = self.library.get(paper_id)
        pdf_url: str | None = None
        resolved_from = ""
        if paper and paper.pdf_url:
            # 检索源提供的开放链接优先（arXiv/S2 openAccessPdf 等），避免绕 Unpaywall
            pdf_url = paper.pdf_url
            resolved_from = paper.source
        elif paper_id.startswith("arxiv:"):
            pdf_url = f"https://arxiv.org/pdf/{paper_id[6:]}.pdf"
            resolved_from = "arxiv"
        elif paper_id.startswith("doi:") or (paper and paper.doi):
            doi = paper_id[4:] if paper_id.startswith("doi:") else (paper.doi if paper else "")
            info = await oa_src.resolve_open_pdf(
                self.http, doi, email=self.settings.unpaywall_email
            )
            pdf_url = info.get("pdf_url")
            resolved_from = "unpaywall"
        if not pdf_url:
            raise oa_src.UnpaywallError(f"未找到开放 PDF：{paper_id}")

        result = await download_pdf(self.http, pdf_url, paper_id, self.pdf_dir)
        self.library.attach_pdf(paper_id, result["path"], result["sha256"], result["num_bytes"])
        return {"cached": False, "resolved_from": resolved_from, "pdf_url": pdf_url, **result}

    # ---------- 库管理 / 引用 ----------
    def list_library(
        self, *, keyword: str = "", tag: str = "", status: str = "", limit: int = 100
    ) -> list[LiteraturePaper]:
        return self.library.list_papers(keyword=keyword, tag=tag, status=status, limit=limit)

    def get_paper(self, paper_id: str) -> LiteraturePaper | None:
        return self.library.get(paper_id)

    def set_tag(self, paper_id: str, tag: str) -> None:
        self.library.set_tag(paper_id, tag)

    def set_reading_status(self, paper_id: str, status: str, note: str = "") -> None:
        self.library.set_status(paper_id, status, note)

    def build_bibtex(self, paper_ids: list[str]) -> str:
        papers = [self.library.get(pid) for pid in paper_ids]
        missing = [pid for pid, p in zip(paper_ids, papers, strict=False) if p is None]
        if missing:
            raise KeyError(f"文献库中不存在: {missing}")
        return bibtex_mod.build_bibtex([p for p in papers if p is not None])

    async def aclose(self) -> None:
        if self._owns_http:
            await self.http.aclose()
        self.library.close()
