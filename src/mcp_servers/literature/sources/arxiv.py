"""arXiv Atom API（http://export.arxiv.org/api/query）。"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.schemas import LiteraturePaper

ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}
ARXIV_API = "https://export.arxiv.org/api/query"


def _arxiv_id_from_url(raw_id: str) -> str:
    # http://arxiv.org/abs/1707.06347v2 -> 1707.06347
    m = re.search(r"abs/([^v\s]+)(v\d+)?$", raw_id.strip())
    return m.group(1) if m else raw_id.strip()


def parse_arxiv_atom(xml_text: str) -> list[LiteraturePaper]:
    root = ET.fromstring(xml_text)
    papers: list[LiteraturePaper] = []
    for entry in root.findall("a:entry", ATOM_NS):
        raw_id = (entry.findtext("a:id", default="", namespaces=ATOM_NS) or "").strip()
        arxiv_id = _arxiv_id_from_url(raw_id)
        title = re.sub(r"\s+", " ", entry.findtext("a:title", default="", namespaces=ATOM_NS) or "").strip()
        abstract = re.sub(
            r"\s+", " ", entry.findtext("a:summary", default="", namespaces=ATOM_NS) or ""
        ).strip()
        published = entry.findtext("a:published", default="", namespaces=ATOM_NS) or ""
        year = int(published[:4]) if published[:4].isdigit() else None
        authors = [
            (a.findtext("a:name", default="", namespaces=ATOM_NS) or "").strip()
            for a in entry.findall("a:author", ATOM_NS)
        ]
        pdf_url = None
        for link in entry.findall("a:link", ATOM_NS):
            if link.get("title") == "pdf":
                pdf_url = link.get("href")
        if pdf_url is None:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        papers.append(
            LiteraturePaper(
                paper_id=f"arxiv:{arxiv_id}",
                title=title,
                authors=[a for a in authors if a],
                year=year,
                abstract=abstract,
                url=f"https://arxiv.org/abs/{arxiv_id}",
                pdf_url=pdf_url,
                source="arxiv",
            )
        )
    return papers


async def search_arxiv(
    client: LiteratureHTTPClient,
    query: str,
    *,
    year_from: int | None = None,
    year_to: int | None = None,
    max_results: int = 10,
) -> list[LiteraturePaper]:
    params: dict[str, object] = {
        "search_query": f"all:{query}",
        "start": 0,
        "max_results": max_results,
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    xml_text = await client.get_text(ARXIV_API, params=params)
    papers = parse_arxiv_atom(xml_text)
    if year_from is not None:
        papers = [p for p in papers if (p.year or 0) >= year_from]
    if year_to is not None:
        papers = [p for p in papers if (p.year or 0) <= year_to]
    return papers
