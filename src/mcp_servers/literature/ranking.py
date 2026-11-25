"""相关性粗排：标题/摘要词命中 + 新近性 + 被引（供 agent 精排前的候选缩减）。"""

from __future__ import annotations

import math
import re

from mcp_servers.literature.schemas import LiteraturePaper


def _terms(query: str) -> list[str]:
    return [t for t in re.split(r"[^a-zA-Z0-9一-鿿]+", query.lower()) if len(t) > 1]


def _term_hits(terms: list[str], text: str, weight: float) -> float:
    if not text:
        return 0.0
    low = text.lower()
    return sum(weight for t in terms if t in low)


def rank(papers: list[LiteraturePaper], query: str) -> list[LiteraturePaper]:
    terms = _terms(query)
    scored: list[LiteraturePaper] = []
    for p in papers:
        relevance = (
            _term_hits(terms, p.title, 3.0)
            + _term_hits(terms, p.abstract, 1.0)
            + _term_hits(terms, " ".join(p.authors) + " " + " ".join(p.keywords), 0.5)
        )
        recency = ((p.year or 2000) - 2000) / 25.0 * 2.0
        popularity = math.log1p(p.citation_count or 0) / math.log(1000) * 2.0
        p.score = round(relevance + max(recency, 0) + popularity, 4)
        scored.append(p)
    scored.sort(key=lambda x: x.score or 0, reverse=True)
    return scored
