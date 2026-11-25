"""Semantic Scholar Graph API（https://api.semanticscholar.org/graph/v1）。"""

from __future__ import annotations

from typing import Any

from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.schemas import LiteraturePaper

S2_SEARCH = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,authors,year,abstract,externalIds,url,openAccessPdf,venue,citationCount"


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
    payload = await client.get_json(S2_SEARCH, params=params, headers=headers)
    papers = parse_s2(payload)
    if min_citations is not None:
        papers = [p for p in papers if (p.citation_count or 0) >= min_citations]
    return papers
