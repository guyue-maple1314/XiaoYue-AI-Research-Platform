"""Crossref REST API（https://api.crossref.org/works），走 polite pool。"""

from __future__ import annotations

import re
from typing import Any

from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.schemas import LiteraturePaper

CROSSREF_WORKS = "https://api.crossref.org/works"
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _strip_jats(text: str | None) -> str:
    if not text:
        return ""
    return _WS_RE.sub(" ", _TAG_RE.sub("", text)).strip()


def _year_from_item(item: dict[str, Any]) -> int | None:
    for key in ("published-print", "published-online", "issued", "created"):
        date_parts = (item.get(key) or {}).get("date-parts") or []
        if date_parts and date_parts[0]:
            y = date_parts[0][0]
            if isinstance(y, int):
                return y
    return None


def parse_crossref(payload: dict[str, Any]) -> list[LiteraturePaper]:
    items = (payload.get("message") or {}).get("items", []) or []
    papers: list[LiteraturePaper] = []
    for item in items:
        title_list = item.get("title") or []
        title = _WS_RE.sub(" ", title_list[0]).strip() if title_list else ""
        if not title:
            continue
        authors = [
            " ".join(p for p in [a.get("given"), a.get("family")] if p).strip()
            for a in item.get("author", [])
        ]
        venue_list = item.get("container-title") or []
        doi = item.get("DOI") or ""
        papers.append(
            LiteraturePaper(
                paper_id=f"doi:{doi.lower()}" if doi else f"crossref:{item.get('URL', title)}",
                title=title,
                authors=[a for a in authors if a],
                year=_year_from_item(item),
                abstract=_strip_jats(item.get("abstract")),
                url=item.get("URL") or (f"https://doi.org/{doi}" if doi else ""),
                doi=doi or None,
                venue=venue_list[0] if venue_list else None,
                citation_count=item.get("is-referenced-by-count"),
                source="crossref",
            )
        )
    return papers


async def search_crossref(
    client: LiteratureHTTPClient,
    query: str,
    *,
    year_from: int | None = None,
    year_to: int | None = None,
    rows: int = 10,
    mailto: str = "",
) -> list[LiteraturePaper]:
    params: dict[str, object] = {"query": query, "rows": rows, "select": "DOI,title,author,issued,created,published-print,published-online,container-title,abstract,URL,is-referenced-by-count,type"}
    if mailto:
        # polite pool：不带 mailto 的匿名请求会被 Crossref 限流 429
        params["mailto"] = mailto
    filters = []
    if year_from is not None:
        filters.append(f"from-pub-date:{year_from}")
    if year_to is not None:
        filters.append(f"until-pub-date:{year_to}")
    if filters:
        params["filter"] = ",".join(filters)
    payload = await client.get_json(CROSSREF_WORKS, params=params)
    return parse_crossref(payload)
