"""跨源文献去重：DOI / 规范 ID 精确匹配 + 标题高相似度归并。"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from mcp_servers.literature.schemas import LiteraturePaper

_TITLE_SIM_THRESHOLD = 0.92


def canonical_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def canonical_doi(doi: str | None) -> str:
    if not doi:
        return ""
    d = doi.strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    return d


def _merge(keep: LiteraturePaper, other: LiteraturePaper) -> LiteraturePaper:
    """以 keep 为主，用 other 补齐空字段。"""
    data = keep.model_dump()
    other_data = other.model_dump()
    for key, value in other_data.items():
        cur = data.get(key)
        if key in {"paper_id", "source", "score"}:
            continue
        if cur in (None, "", []) and value not in (None, "", []):
            data[key] = value
    # DOI/作者尽量合并补全
    if not data.get("doi") and other_data.get("doi"):
        data["doi"] = other_data["doi"]
    if other_data.get("pdf_url") and not data.get("pdf_url"):
        data["pdf_url"] = other_data["pdf_url"]
    data["authors"] = list(dict.fromkeys((data.get("authors") or []) + other.authors))
    data["keywords"] = list(dict.fromkeys((data.get("keywords") or []) + other.keywords))
    if (other.citation_count or 0) > (data.get("citation_count") or 0):
        data["citation_count"] = other.citation_count
    return LiteraturePaper(**data)


def dedupe(papers: list[LiteraturePaper]) -> list[LiteraturePaper]:
    """保持首现顺序的去重；同 DOI 或标题高度相似视为同一篇。"""
    result: list[LiteraturePaper] = []
    doi_index: dict[str, int] = {}
    titles: list[str] = []

    for p in papers:
        doi = canonical_doi(p.doi)
        if doi and doi in doi_index:
            idx = doi_index[doi]
            result[idx] = _merge(result[idx], p)
            continue
        ct = canonical_title(p.title)
        hit_idx = -1
        if ct:
            for i, existing in enumerate(titles):
                if SequenceMatcher(None, ct, existing).ratio() >= _TITLE_SIM_THRESHOLD:
                    hit_idx = i
                    break
        if hit_idx >= 0:
            result[hit_idx] = _merge(result[hit_idx], p)
            if doi:
                doi_index[doi] = hit_idx
            continue
        idx = len(result)
        result.append(p)
        titles.append(ct)
        if doi:
            doi_index[doi] = idx
    return result
