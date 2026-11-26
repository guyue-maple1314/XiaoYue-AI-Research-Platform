"""题录导入解析器：RIS / BibTeX（纯函数、无网络，便于离线单测）。

知网无公开 API 且不可爬取，可行落地是导入用户从知网网页端点「导出」得到的题录文件：
知网支持 EndNote / RefWorks / NoteExpress / BibTeX，前三种本质都是 RIS 或其变体。
"""

from __future__ import annotations

import hashlib
import re
from functools import partial

from mcp_servers.literature.schemas import LiteraturePaper

#: RIS 行格式：`TY  - JOUR`（两位大写标签 + 连字符 + 值）
_RIS_TAG_RE = re.compile(r"^([A-Z][A-Z0-9])\s{0,2}-\s?(.*)$")
_YEAR_RE = re.compile(r"(\d{4})")
_WS_RE = re.compile(r"\s+")

#: RIS 作者名常见形态 "Last, First" 需要翻转
_AUTHOR_SPLIT_RE = re.compile(r"\s+and\s+", re.IGNORECASE)


def _norm_author_ris(name: str) -> str:
    """RIS 作者名规整：`Schulman, John` -> `John Schulman`。"""
    name = _WS_RE.sub(" ", (name or "").strip())
    if "," in name:
        parts = [p.strip() for p in name.split(",", 1)]
        if len(parts) == 2 and parts[1]:
            return f"{parts[1]} {parts[0]}".strip()
    return name


def _first_year(raw: str | None) -> int | None:
    if not raw:
        return None
    m = _YEAR_RE.search(raw)
    return int(m.group(1)) if m else None


def _title_hash(title: str) -> str:
    return hashlib.sha1(title.strip().lower().encode("utf-8")).hexdigest()[:12]


def _split_ris_records(text: str) -> list[list[tuple[str, str]]]:
    """把 RIS 文本切成记录，每条记录是 (标签, 值) 序列；支持多行续写。"""
    records: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        m = _RIS_TAG_RE.match(line.strip())
        if not m:
            # 续行：并入上一个标签的值（长摘要/标题折行）
            if current:
                tag, value = current[-1]
                current[-1] = (tag, f"{value} {line.strip()}".strip())
            continue
        tag, value = m.group(1), m.group(2).strip()
        if tag == "TY":
            if current:
                records.append(current)
            current = [(tag, value)]
        elif tag == "ER":
            if current:
                records.append(current)
            current = []
        else:
            current.append((tag, value))
    if current:
        records.append(current)
    return records


def _first_field(fields: dict[str, list[str]], *tags: str) -> str:
    for tag in tags:
        if fields.get(tag):
            return fields[tag][0]
    return ""


def parse_ris(text: str) -> list[LiteraturePaper]:
    """解析 RIS 题录（知网 EndNote/RefWorks/NoteExpress 导出均为 RIS 或其变体）。"""
    papers: list[LiteraturePaper] = []
    for record in _split_ris_records(text):
        fields: dict[str, list[str]] = {}
        for tag, value in record:
            if value:
                fields.setdefault(tag, []).append(value)

        # partial 绑定当前记录的 fields（避免闭包捕获循环变量）
        first = partial(_first_field, fields)

        title = _WS_RE.sub(" ", first("TI", "T1", "BT")).strip()
        if not title:
            continue
        authors = [
            _norm_author_ris(a)
            for tag in ("AU", "A1")
            for a in fields.get(tag, [])
            if a.strip()
        ]
        doi = first("DO")
        url = first("UR", "L1")
        abstract = first("AB", "N2")
        journal = first("JO", "T2", "JF", "JA", "PB")
        volume = first("VL")
        issue = first("IS")
        pages = "-".join(p for p in (first("SP"), first("EP")) if p)
        venue = journal or None
        if venue and (volume or issue or pages):
            detail = ", ".join(p for p in (f"vol. {volume}" if volume else "",
                                           f"no. {issue}" if issue else "",
                                           pages) if p)
            venue = f"{venue} ({detail})" if detail else venue
        papers.append(
            LiteraturePaper(
                paper_id=f"doi:{doi.lower()}" if doi else f"ris:{_title_hash(title)}",
                title=title,
                authors=authors,
                year=_first_year(first("PY", "Y1", "DA")),
                abstract=abstract,
                url=url or (f"https://doi.org/{doi}" if doi else ""),
                doi=doi or None,
                venue=venue,
                source="import:ris",
            )
        )
    return papers


# ------------------------------------------------------------------ BibTeX

_ENTRY_START_RE = re.compile(r"@\s*([A-Za-z]+)\s*[{(]")
_FIELD_NAME_RE = re.compile(r"\s*([A-Za-z][\w\-:]*)\s*=\s*")


def _iter_bibtex_entries(text: str) -> list[str]:
    """切出每个 `@type{...}` 花括号内的正文（值里的嵌套花括号会正确配对）。"""
    bodies: list[str] = []
    pos = 0
    while True:
        m = _ENTRY_START_RE.search(text, pos)
        if not m:
            break
        open_ch = text[m.end() - 1]
        close_ch = "}" if open_ch == "{" else ")"
        depth = 0
        i = m.end() - 1
        while i < len(text):
            ch = text[i]
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    break
            i += 1
        bodies.append(text[m.end():i])
        pos = i + 1
    return bodies


def _parse_bibtex_fields(body: str) -> tuple[str, dict[str, str]]:
    """解析条目正文：返回 (citekey, {字段名小写: 值})。"""
    key = ""
    rest = body
    m = re.match(r"\s*([^,\s]+)\s*,", body)
    if m:
        key = m.group(1).strip()
        rest = body[m.end():]

    fields: dict[str, str] = {}
    pos = 0
    while pos < len(rest):
        fm = _FIELD_NAME_RE.match(rest, pos)
        if not fm:
            break
        name = fm.group(1).lower()
        pos = fm.end()
        if pos >= len(rest):
            break
        ch = rest[pos]
        if ch == "{":
            depth = 0
            j = pos
            while j < len(rest):
                if rest[j] == "{":
                    depth += 1
                elif rest[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            value = rest[pos + 1:j]
            pos = j + 1
        elif ch == '"':
            j = rest.find('"', pos + 1)
            if j < 0:
                j = len(rest)
            value = rest[pos + 1:j]
            pos = j + 1
        else:
            vm = re.match(r"[^,\s]+", rest[pos:])
            value = vm.group(0) if vm else ""
            pos += len(value)
        fields[name] = _WS_RE.sub(" ", value).strip()
        # 跳过字段间逗号
        cm = re.match(r"\s*,\s*", rest[pos:])
        if cm:
            pos += cm.end()
    return key, fields


def _norm_author_bibtex(name: str) -> str:
    """`Schulman, John` -> `John Schulman`；已是 `John Schulman` 则原样返回。"""
    name = _WS_RE.sub(" ", (name or "").strip().strip("{}\"")).strip()
    if name.count(",") == 1:
        last, first = (p.strip() for p in name.split(",", 1))
        if last and first:
            return f"{first} {last}"
    return name


def _clean_value(raw: str) -> str:
    """去掉 BibTeX 值里的包裹花括号并压缩空白。"""
    return _WS_RE.sub(" ", (raw or "").replace("{", "").replace("}", "")).strip()


def parse_bibtex(text: str) -> list[LiteraturePaper]:
    """解析 BibTeX 题录（支持花括号/引号两种值包裹，作者按 `and` 拆分）。"""
    papers: list[LiteraturePaper] = []
    for body in _iter_bibtex_entries(text):
        citekey, fields = _parse_bibtex_fields(body)
        title = _clean_value(fields.get("title", ""))
        if not title:
            continue
        authors = [
            _norm_author_bibtex(a)
            for a in _AUTHOR_SPLIT_RE.split(fields.get("author", ""))
            if a.strip() and a.strip().lower() != "and"
        ]
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", fields.get("doi", "").strip(), flags=re.I)
        url = fields.get("url", "").strip()
        venue = _clean_value(fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or "")
        papers.append(
            LiteraturePaper(
                paper_id=f"doi:{doi.lower()}" if doi else f"bib:{citekey or _title_hash(title)}",
                title=title,
                authors=authors,
                year=_first_year(fields.get("year") or fields.get("date")),
                abstract=_clean_value(fields.get("abstract", "")),
                url=url or (f"https://doi.org/{doi}" if doi else ""),
                doi=doi or None,
                venue=venue or None,
                source="import:bibtex",
            )
        )
    return papers


def detect_and_parse(text: str) -> tuple[str, list[LiteraturePaper]]:
    """自动识别题录格式并解析，返回 `(format, papers)`；无法识别则抛 ValueError。"""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("无法识别的题录格式")
    if raw.startswith("@") and "{" in raw:
        papers = parse_bibtex(raw)
        if papers:
            return "bibtex", papers
    if re.search(r"(?m)^\s*TY\s{0,2}-", raw):
        papers = parse_ris(raw)
        if papers:
            return "ris", papers
    # 兜底：两种都试一遍
    papers = parse_bibtex(raw)
    if papers:
        return "bibtex", papers
    papers = parse_ris(raw)
    if papers:
        return "ris", papers
    raise ValueError("无法识别的题录格式")
