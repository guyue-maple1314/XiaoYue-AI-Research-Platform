"""报告引用审计（TR-13.1）：关键结论的证据引用覆盖率统计与可解析性校验。

覆盖率 = 含结论句（带效应词）且行内标注可解析证据引用的比例；阈值 0.9。
"""

from __future__ import annotations

import re

# 结论句提示词（出现即视为「关键结论」候选行）
CONCLUSION_HINTS = (
    "提升", "降低", "显著", "支持", "不显著", "优于", "劣于", "下降", "增加", "减少",
    "达到", "导致", "表明", "说明", "证明", "拒绝",
)
_STRUCT_PREFIXES = ("#", "|", "---", "![", ">[", "> [")
_REF_PATTERN = re.compile(r"\[([^\[\]\n]{2,80}?)\]")
_EVIDENCE_ID_PATTERN = re.compile(r"-ev\d+$")


def _is_structure_line(line: str) -> bool:
    return not line or line.startswith(_STRUCT_PREFIXES)


def extract_citations(line: str) -> list[str]:
    """提取行内引用标记内容（去除 markdown 链接语法的半段）。"""
    found = []
    for m in _REF_PATTERN.finditer(line):
        content = m.group(1).strip()
        if content.startswith("^") or content.startswith("!") or "(" in content:
            continue
        found.append(content)
    return found


def audit_citations(markdown: str, known_evidence_ids: set[str] | None = None) -> dict:
    """审计报告：返回覆盖率、可解析引用列表与未解析引用。

    known_evidence_ids 给定时，引用须命中集合才算「可解析」；否则按 -evN 模式判定。
    """
    known = known_evidence_ids or set()
    conclusion_lines: list[str] = []
    uncited_lines: list[str] = []
    with_citation = 0
    all_citations: list[str] = []
    unresolved: list[str] = []
    for raw in markdown.splitlines():
        line = raw.strip()
        if _is_structure_line(line):
            continue
        if not any(h in line for h in CONCLUSION_HINTS):
            continue
        conclusion_lines.append(line)
        cites = extract_citations(line)
        resolvable = 0
        for c in cites:
            all_citations.append(c)
            base = c.split()[0].rstrip("，。;；")
            if known:
                # 宽松命中：完整 id 或 id 作为前缀（如 [arxiv:xxx-ev3] 或 [ev3 指出]）
                ok = any(k == base or k in c for k in known)
            else:
                ok = bool(_EVIDENCE_ID_PATTERN.search(c)) or base.lower().startswith("ev")
            if ok:
                resolvable += 1
            else:
                unresolved.append(c)
        if resolvable:
            with_citation += 1
        else:
            uncited_lines.append(line)
    n = len(conclusion_lines)
    coverage = (with_citation / n) if n else 0.0
    return {
        "n_conclusion_lines": n,
        "n_with_citation": with_citation,
        "coverage": round(coverage, 4),
        "passed": bool(n > 0 and coverage >= 0.9),
        "citations": all_citations,
        "n_citations": len(all_citations),
        "unresolved": unresolved,
        "n_unresolved": len(unresolved),
        "uncited_lines": uncited_lines,
        "n_uncited": len(uncited_lines),
    }


def audit_report_text(markdown: str, evidence_ids: list[str]) -> dict:
    return audit_citations(markdown, set(evidence_ids))