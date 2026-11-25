"""InternVL 图表抽数的结构化输出契约。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class DataPoint(BaseModel):
    x: float | int | str | None = None
    y: float | int | None = None
    label: str = ""


class DataSeries(BaseModel):
    name: str  # 图例名称
    color: str = ""
    points: list[DataPoint] = Field(default_factory=list)


class FigureExtraction(BaseModel):
    figure_type: str  # line / bar / scatter / table / diagram / other
    title: str = ""
    x_label: str = ""
    x_unit: str = ""
    y_label: str = ""
    y_unit: str = ""
    x_min: float | None = None
    x_max: float | None = None
    y_min: float | None = None
    y_max: float | None = None
    series: list[DataSeries] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    notes: str = ""
