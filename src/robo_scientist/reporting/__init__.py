"""报告与复现包（T13）：引用审计 + 报告/执行摘要/PPT 大纲/ RUNBOOK + 复现包导出。"""

from robo_scientist.reporting.audit import (
    CONCLUSION_HINTS,
    audit_citations,
    audit_report_text,
    extract_citations,
)
from robo_scientist.reporting.bundle import (
    export_repro_bundle,
    render_executive_summary,
    render_ppt_outline,
    render_runbook,
)

__all__ = [
    "CONCLUSION_HINTS",
    "audit_citations",
    "audit_report_text",
    "export_repro_bundle",
    "extract_citations",
    "render_executive_summary",
    "render_ppt_outline",
    "render_runbook",
]
