"""T6：图表抽数流水线。检测图区域 → 裁剪 → InternVL 输出结构化 JSON。"""

from robo_scientist.figure_pipeline.extract import (
    build_figure_prompt,
    extract_figure_from_region,
    parse_extraction,
    split_region_into_panels,
)
from robo_scientist.figure_pipeline.schemas import DataSeries, FigureExtraction

__all__ = ["FigureExtraction", "DataSeries", "build_figure_prompt", "parse_extraction",
           "extract_figure_from_region", "split_region_into_panels"]
