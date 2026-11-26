"""Semantic Scholar Graph API（https://api.semanticscholar.org/graph/v1）。

无 API Key 时该端点极容易 429（共享池限流），这里把 429 改写成明确提示，
并让上层（search_all）快速失败，不拖慢其它源。
"""

from __future__ import annotations

from typing import Any

import httpx

from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.schemas import LiteraturePaper

S2_SEARCH = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,authors,year,abstract,externalIds,url,openAccessPdf,venue,citationCount"
S2_RATE_LIMIT_HINT = "Semantic Scholar 已限流（HTTP 429），请配置 SEMANTIC_SCHOLAR_API_KEY（免费申请）以提升配额"


def parse_s2(payload: dict[str, Any]) -> list[LiteraturePaper]:
    papers: list[LiteraturePaper] = []
    for item in payload.get("data", []) or []:
        ext = item.get("externalIds") or {}
        pdf = item.get("openAccessPdf") or {}
        papers.append(
            LiteraturePaper(
                paper_id=f"s2:{item.get('paperId', '')}",
                title=item.get("title") or "",
                authors=[a.get("name", "") for a in item.get("authors", []) if a.get("name")],
                year=item.get("year"),
                abstract=item.get("abstract") or "",
                url=item.get("url") or "",
                pdf_url=pdf.get("url"),
                doi=ext.get("DOI"),
                venue=item.get("venue") or None,
                citation_count=item.get("citationCount"),
                source="semantic_scholar",
            )
        )
    return [p for p in papers if p.title]


async def search_semantic_scholar(
    client: LiteratureHTTPClient,
    query: str,
    *,
    year_from: int | None = None,
    year_to: int | None = None,
    min_citations: int | None = None,
    limit: int = 10,
    api_key: str = "",
) -> list[LiteraturePaper]:
    params: dict[str, object] = {"query": query, "limit": limit, "fields": S2_FIELDS}
    year_parts = []
    if year_from is not None:
        year_parts.append(str(year_from))
    if year_to is not None:
        year_parts.append(str(year_to))
    if year_parts:
        params["year"] = "-".join(year_parts) if len(year_parts) == 2 else f"{year_from}-"
    headers = {"x-api-key": api_key} if api_key else None
    try:
        payload = await client.get_json(S2_SEARCH, params=params, headers=headers)
    except httpx.HTTPStatusError as exc:
        if exc.response is not None and exc.response.status_code == 429:
            raise RuntimeError(S2_RATE_LIMIT_HINT) from exc
        raise
    papers = parse_s2(payload)
    if min_citations is not None:
        papers = [p for p in papers if (p.citation_count or 0) >= min_citations]
    return papers
