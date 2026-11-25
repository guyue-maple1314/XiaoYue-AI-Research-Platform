"""T6：PDF 结构化解析（PyMuPDF）。提取正文/章节/参考文献/图表区域，建立引用锚点。"""

from robo_scientist.pdf_parser.parser import parse_pdf
from robo_scientist.pdf_parser.schemas import (
    FigureRegion,
    PdfDocument,
    ReferenceEntry,
    Section,
    Span,
    TableRegion,
)

__all__ = [
    "FigureRegion",
    "PdfDocument",
    "ReferenceEntry",
    "Section",
    "Span",
    "TableRegion",
    "parse_pdf",
]
