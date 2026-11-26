"""OpenAlex API（https://api.openalex.org/works），走 polite pool（mailto）。

覆盖面最广的开放学术元数据源：无需 API Key，加 mailto 即进入 polite pool。
摘要以 `abstract_inverted_index`（词→位置）形式返回，需要逆变换还原成句子。
"""

from __future__ import annotations

import re
from typing import Any

from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.schemas import LiteraturePaper

OPENALEX_WORKS = "https://api.openalex.org/works"
#: 只保留学术文献类条目，过滤 dataset / paratext / component 等噪音
_KEEP_TYPES = {"article", "preprint", "review", "book-chapter", "proceedings-article"}
_DOI_PREFIX_RE = re.compile(r"^https?://(dx\.)?doi\.org/", re.IGNORECASE)
_OPENALEX_ID_PREFIX = "https://openalex.org/"
_WS_RE = re.compile(r"\s+")


def _abstract_from_inverted_index(index: dict[str, list[int]] | None) -> str:
    """把 OpenAlex 的倒排索引还原为连续摘要文本。"""
    if not index:
        return ""
    slots: dict[int, str] = {}
    for word, positions in index.items():
        for pos in positions or []:
            if isinstance(pos, int):
                slots[pos] = word
    if not slots:
        return ""
    words = [slots.get(i, "") for i in range(max(slots) + 1)]
    return _WS_RE.sub(" ", " ".join(words)).strip()


def _strip_doi(raw: str | None) -> str:
    if not raw:
        return ""
    return _DOI_PREFIX_RE.sub("", raw.strip())


def _paper_id(item: dict[str, Any], doi: str) -> str:
    if doi:
        return f"doi:{doi.lower()}"
    oa_id = str(item.get("id") or "").strip()
    if oa_id.startswith(_OPENALEX_ID_PREFIX):
        oa_id = oa_id[len(_OPENALEX_ID_PREFIX):]
    return f"openalex:{oa_id}"


def _pdf_url(item: dict[str, Any]) -> str | None:
    best = item.get("best_oa_location") or {}
    primary = item.get("primary_location") or {}
    return best.get("pdf_url") or primary.get("pdf_url") or None


def _landing_url(item: dict[str, Any], doi: str) -> str:
    primary = item.get("primary_location") or {}
    landing = primary.get("landing_page_url")
    if landing:
        return landing
    if doi:
        return f"https://doi.org/{doi}"
    return str(item.get("id") or "")


def parse_openalex(payload: dict[str, Any]) -> list[LiteraturePaper]:
    """纯函数：把 OpenAlex /works 响应解析为统一 schema（无 IO，便于离线测试）。"""
    results = payload.get("results") or []
    papers: list[LiteraturePaper] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        if item.get("type") not in _KEEP_TYPES:
            continue
        title = _WS_RE.sub(" ", str(item.get("title") or item.get("display_name") or "")).strip()
        if not title:
            continue
        doi = _strip_doi(item.get("doi"))
        authors = [
            str((authorship.get("author") or {}).get("display_name") or "").strip()
            for authorship in item.get("authorships") or []
        ]
        primary = item.get("primary_location") or {}
        source_info = primary.get("source") or {}
        papers.append(
            LiteraturePaper(
                paper_id=_paper_id(item, doi),
                title=title,
                authors=[a for a in authors if a],
                year=item.get("publication_year"),
                abstract=_abstract_from_inverted_index(item.get("abstract_inverted_index")),
                url=_landing_url(item, doi),
                pdf_url=_pdf_url(item),
                doi=doi or None,
                venue=source_info.get("display_name") or None,
                citation_count=item.get("cited_by_count"),
                source="openalex",
            )
        )
    return papers


async def search_openalex(
    client: LiteratureHTTPClient,
    query: str,
    *,
    year_from: int | None = None,
    year_to: int | None = None,
    per_page: int = 10,
    mailto: str = "",
) -> list[LiteraturePaper]:
    params: dict[str, object] = {"search": query, "per-page": per_page}
    if mailto:
        # polite pool：带上联系邮箱可获得更高配额、更少 429
        params["mailto"] = mailto
    filters: list[str] = []
    if year_from is not None:
        filters.append(f"from_publication_date:{year_from}-01-01")
    if year_to is not None:
        filters.append(f"to_publication_date:{year_to}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    payload = await client.get_json(OPENALEX_WORKS, params=params)
    return parse_openalex(payload)
