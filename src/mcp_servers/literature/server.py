"""文献检索 MCP Server 入口（MCP 2.x MCPServer，stdio transport）。

启动：
    python -m mcp_servers.literature.server
配置：环境变量（.env）UNPAYWALL_EMAIL / SEMANTIC_SCHOLAR_API_KEY / ROBO_DATA_DIR。
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from mcp_servers.literature.service import DEFAULT_SOURCES, LiteratureService

TOOL_NAMES = (
    "search_arxiv",
    "search_semantic_scholar",
    "search_crossref",
    "search_all",
    "fetch_open_pdf",
    "list_library",
    "get_paper",
    "set_tag",
    "set_reading_status",
    "build_bibtex",
    "import_bibliography",
)


def create_server(service: LiteratureService) -> MCPServer:
    mcp = MCPServer(
        name="robo-literature",
        version="0.1.0",
        description="晓悦 XiaoYue 文献检索 MCP：OpenAlex/arXiv/Semantic Scholar/Crossref 检索、开放 PDF 归档、本地文献库、题录导入与 BibTeX。",
    )

    @mcp.tool()
    async def search_arxiv(
        query: str,
        year_from: int | None = None,
        year_to: int | None = None,
        max_results: int = 10,
    ) -> list[dict]:
        """检索 arXiv（AI/机器人预印本主通道），返回统一 schema 并自动入库粗排。"""
        papers = await service.search_arxiv(
            query, year_from=year_from, year_to=year_to, max_results=max_results
        )
        return [p.model_dump() for p in papers]

    @mcp.tool()
    async def search_semantic_scholar(
        query: str,
        year_from: int | None = None,
        year_to: int | None = None,
        min_citations: int | None = None,
        limit: int = 10,
    ) -> list[dict]:
        """检索 Semantic Scholar（含被引数、开放 PDF 链接，支持被引过滤）。"""
        papers = await service.search_semantic_scholar(
            query,
            year_from=year_from,
            year_to=year_to,
            min_citations=min_citations,
            limit=limit,
        )
        return [p.model_dump() for p in papers]

    @mcp.tool()
    async def search_crossref(
        query: str,
        year_from: int | None = None,
        year_to: int | None = None,
        rows: int = 10,
    ) -> list[dict]:
        """检索 Crossref（出版元数据主通道，走 polite pool）。"""
        papers = await service.search_crossref(
            query, year_from=year_from, year_to=year_to, rows=rows
        )
        return [p.model_dump() for p in papers]

    @mcp.tool()
    async def search_all(
        query: str,
        sources: list[str] | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        per_source_limit: int = 8,
        min_citations: int | None = None,
    ) -> list[dict]:
        """跨源检索 + 跨源去重 + 相关性粗排，返回合并候选列表。"""
        srcs = tuple(sources or DEFAULT_SOURCES)
        papers = await service.search_all(
            query,
            sources=srcs,
            year_from=year_from,
            year_to=year_to,
            per_source_limit=per_source_limit,
            min_citations=min_citations,
        )
        return [p.model_dump() for p in papers]

    @mcp.tool()
    async def fetch_open_pdf(paper_id: str) -> dict:
        """按规范 ID（arxiv:xxx / doi:xxx / s2:xxx）下载合法开放 PDF 并归档，返回路径与 sha256。"""
        return await service.fetch_open_pdf(paper_id)

    @mcp.tool()
    async def list_library(
        keyword: str = "", tag: str = "", status: str = "", limit: int = 100
    ) -> list[dict]:
        """浏览本地文献库（可按关键词/标签/阅读状态过滤）。"""
        return [p.model_dump() for p in service.list_library(
            keyword=keyword, tag=tag, status=status, limit=limit
        )]

    @mcp.tool()
    def get_paper(paper_id: str) -> dict | None:
        """按规范 ID 获取本地库中的单篇文献。"""
        p = service.get_paper(paper_id)
        return p.model_dump() if p else None

    @mcp.tool()
    def set_tag(paper_id: str, tag: str) -> dict:
        """为文献打标签。"""
        service.set_tag(paper_id, tag)
        return {"paper_id": paper_id, "tag": tag, "ok": True}

    @mcp.tool()
    def set_reading_status(paper_id: str, status: str, note: str = "") -> dict:
        """更新阅读状态（unread/reading/read/cited 等自定义状态）。"""
        service.set_reading_status(paper_id, status, note)
        return {"paper_id": paper_id, "status": status, "ok": True}

    @mcp.tool()
    def build_bibtex(paper_ids: list[str]) -> str:
        """按库中规范 ID 列表生成去重 citekey 的 BibTeX。"""
        return service.build_bibtex(paper_ids)

    @mcp.tool()
    def import_bibliography(text: str) -> dict:
        """导入题录文本并入库：支持知网/EndNote/RefWorks/NoteExpress 导出的 RIS，以及 BibTeX。

        自动识别格式，返回 {format, imported, papers}。
        """
        return service.import_records(text)

    return mcp


def main() -> None:
    service = LiteratureService()
    server = create_server(service)
    server.run("stdio")


if __name__ == "__main__":
    main()
