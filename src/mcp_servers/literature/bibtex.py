"""由统一 schema 生成 BibTeX。"""

from __future__ import annotations

import re

from mcp_servers.literature.schemas import LiteraturePaper


def _escape(text: str) -> str:
    # BibTeX 特殊字符；反斜杠先转
    text = text.replace("\\", "\\textbackslash{}")
    for ch in "&%$#_{}":
        text = text.replace(ch, f"\\{ch}")
    return text


def _cite_key(p: LiteraturePaper) -> str:
    first = "unknown"
    if p.authors:
        first = re.sub(r"[^A-Za-z]", "", p.authors[0].split()[-1] or "unknown").lower() or "unknown"
    word = ""
    for w in re.split(r"[^A-Za-z]+", p.title):
        if len(w) >= 4:
            word = w.lower()
            break
    return f"{first}{p.year or 'nd'}{word}"


def paper_to_bibtex(p: LiteraturePaper) -> str:
    fields: list[tuple[str, str]] = [("title", _escape(p.title))]
    if p.authors:
        fields.append(("author", _escape(" and ".join(p.authors))))
    if p.year:
        fields.append(("year", str(p.year)))
    if p.venue:
        fields.append(("journal", _escape(p.venue)))
    if p.doi:
        fields.append(("doi", _escape(p.doi)))
    if p.url:
        fields.append(("url", _escape(p.url)))
    body = ",\n  ".join(f"{k} = {{{v}}}" for k, v in fields)
    return f"@article{{{_cite_key(p)},\n  {body}\n}}"


def build_bibtex(papers: list[LiteraturePaper]) -> str:
    seen: set[str] = set()
    blocks: list[str] = []
    for p in papers:
        key = _cite_key(p)
        suffix = 1
        unique = key
        while unique in seen:
            suffix += 1
            unique = f"{key}{suffix}"
        seen.add(unique)
        block = paper_to_bibtex(p)
        if suffix > 1:
            block = block.replace(key + ",", unique + ",", 1)
        blocks.append(block)
    return "\n\n".join(blocks) + "\n"
