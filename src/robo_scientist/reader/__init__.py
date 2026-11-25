"""T6：精读 agent——全文结构化精读 + 证据锚点强制校验（FR-12 / TR-6.2）。"""

from robo_scientist.reader.anchors import resolve_anchor, verify_quote
from robo_scientist.reader.reader import (
    build_page_texts,
    build_reading_text,
    deep_read_paper,
    findings_to_evidences,
    parse_deep_read_json,
)
from robo_scientist.reader.schemas import DeepReadResult, EvidenceAnchor, Finding

__all__ = [
    "DeepReadResult",
    "EvidenceAnchor",
    "Finding",
    "build_page_texts",
    "build_reading_text",
    "deep_read_paper",
    "findings_to_evidences",
    "parse_deep_read_json",
    "resolve_anchor",
    "verify_quote",
]
