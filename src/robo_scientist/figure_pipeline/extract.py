"""图表抽数：prompt 模板 + JSON 解析 + 面板拆分 + 通过模型网关调用 InternVL。"""

from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image

from robo_scientist.figure_pipeline.schemas import FigureExtraction
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.pdf_parser.parser import render_region
from robo_scientist.pdf_parser.schemas import BBox, FigureRegion

SYSTEM_PROMPT = """你是科研图表数据数字化专家。任务：把图中曲线/柱状数据精确还原为数值表。严格按以下协议执行：
0. 每条曲线先确定其 x 定义域（曲线上最左数据点的 x 与最右数据点的 x）。只在定义域内输出采样点，定义域之外禁止输出任何点。若曲线从 x=2 才开始，第一个点就是 x=2，绝不补 x<2 的点。
1. 先定位坐标轴：读出 x/y 轴的标签、单位、最小/最大刻度值。
2. 以轴刻度线为锚点建立像素到数据坐标的映射，后续所有读数都经该映射换算，以最近的网格线/刻度插值。
2b. 刻度稀疏时（如 x 轴只标注 0 和 1）：用已知刻度之间的像素间距做线性外推校准全图；最左/最右数据像素的 x 由该校准映射决定，不得把图像边界或图例位置当作数据边界。
3. 逐条曲线沿 x 轴等间隔取至少 12 个采样点，每个 y 值保留 1 位小数；y 值必须来自曲线的实际像素位置，禁止凭趋势虚构或平滑化。
4. 骤降/骤升段：降前与降后的相邻采样点必须分别落在降前平台值与降后平台值上，不得取中间值；振荡段取振荡包络的中点。
5. 曲线靠颜色与图例一一对应；两条曲线颜色相近时在 notes 说明。
6. 若图含多个并排面板（如图注含 "(left)"/"(right)"）：每个面板独立读数，series 名称用「面板含义+图例名」限定，x 值用各自面板的坐标轴。
7. 柱状图按柱顶位置读数；折线图按线中心读数。
严格输出 JSON，不要输出任何 JSON 之外的解释文字。JSON schema 如下：
{
  "figure_type": "line|bar|scatter|table|diagram|other",
  "title": "图表标题，无法确定则空字符串",
  "x_label": "X轴标签",
  "x_unit": "X轴单位，无则空",
  "y_label": "Y轴标签",
  "y_unit": "Y轴单位，无则空",
  "x_min": number,
  "x_max": number,
  "y_min": number,
  "y_max": number,
  "series": [
    {"name": "图例名称", "color": "颜色英文或hex", "points": [{"x": number, "y": number}, ...]}
  ],
  "confidence": 0.0-1.0,
  "notes": "不确定处说明"
}
只输出可以从图中读取的数值；无法读取的字段留空或 null。
回复的第一个字符必须是 {，最后一个字符必须是 }；禁止输出思考过程、解释或 markdown 代码围栏。"""

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.+?)\s*```", re.DOTALL)


def repair_json_text(text: str) -> str:
    """修复视觉模型常见的 JSON 语法毛病。"""
    t = text
    t = re.sub(r"\}\s*\{", "}, {", t)  # 对象之间漏逗号
    t = re.sub(r"\]\s*\[", "], [", t)  # 数组之间漏逗号
    t = re.sub(r"…|\.\s*\.\s*\.", "", t)  # 省略号
    t = re.sub(r",\s*([}\]])", r"\1", t)  # 尾逗号
    t = re.sub(r",(\s*,)+", ",", t)  # 连续逗号
    return t


def escape_inner_quotes(text: str) -> str:
    """转义 JSON 字符串值内部的裸双引号（中文模型常写 "无效应" 这类强调引号）。

    判定：字符串内遇到的 " 若其后（跳过空白）不是 JSON 结构定界符（, : } ]）或文本末尾，
    则视为内容引号，转义为 \\"。仅在严格 json.loads 失败后作为修复层启用。
    """
    out: list[str] = []
    in_str = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if not in_str:
            out.append(ch)
            if ch == '"':
                in_str = True
        else:
            if ch == "\\":
                out.append(ch)
                if i + 1 < n:
                    out.append(text[i + 1])
                    i += 1
            elif ch == '"':
                j = i + 1
                while j < n and text[j] in " \t\r\n":
                    j += 1
                if j == n or text[j] in ",:}]":
                    out.append(ch)  # 真正的闭合引号
                    in_str = False
                else:
                    out.append('\\"')  # 内容裸引号 → 转义
            else:
                out.append(ch)
        i += 1
    return "".join(out)


def close_truncated_json(text: str) -> str | None:
    """截断 JSON 修复：取最长的结构完整前缀并补齐未闭合括号。"""
    for cut in range(len(text), 0, -1):
        prefix = text[:cut]
        if not prefix.rstrip().endswith(("}", "]")):
            continue
        stack: list[str] = []
        in_str = esc = broken = False
        for ch in prefix:
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch in "{[":
                stack.append(ch)
            elif ch in "}]":
                if not stack or (ch == "}" and stack[-1] != "{") or (ch == "]" and stack[-1] != "["):
                    broken = True
                    break
                stack.pop()
        if broken or in_str:
            continue
        if not stack:
            return prefix
        return prefix + "".join("}" if c == "{" else "]" for c in reversed(stack))
    return None


def loads_lenient_json(body: str) -> dict[str, Any]:
    """统一宽松 JSON 解析：严格 → 语法修复 → 裸引号转义 → 截断补齐；全失败抛原 JSONDecodeError。

    strict=False：模型经常在 JSON 字符串值里输出真实换行/制表符（控制字符），
    严格模式会直接报 Invalid control character；宽松模式允许其通过。
    """
    try:
        return json.loads(body, strict=False)
    except json.JSONDecodeError:
        pass
    healed = escape_inner_quotes(repair_json_text(body))
    try:
        return json.loads(healed, strict=False)
    except json.JSONDecodeError:
        pass
    repaired = close_truncated_json(healed)
    if repaired is None:
        return json.loads(body, strict=False)  # 重新抛出原始 JSONDecodeError
    return json.loads(repaired, strict=False)


def build_figure_prompt(caption: str = "", *, panel_note: str = "") -> str:
    hint = f"\n图表标题/图注：{caption}" if caption else ""
    note = f"\n{panel_note}" if panel_note else ""
    return f"请提取以下科研图表中的数据。{hint}{note}\n{SYSTEM_PROMPT}"


def parse_extraction(text: str) -> FigureExtraction:
    """从 InternVL 回复中解析 JSON（兼容 ```json 代码块，带语法修复与截断补齐）。"""
    m = _JSON_FENCE_RE.search(text)
    if m:
        text = m.group(1)
    # 找第一个 { 到最后一个 }
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"未找到 JSON: {text[:200]}")
    body = text[start : end + 1]
    payload = loads_lenient_json(body)
    return FigureExtraction(**payload)


def _encode_image(png_bytes: bytes) -> str:
    return base64.b64encode(png_bytes).decode("ascii")


def split_region_into_panels(
    pdf_path: str | Path | bytes,
    bbox: BBox,
    *,
    split_dpi: int = 150,
    min_gap_pt: float = 6.0,
    min_panel_pt: float = 30.0,
) -> list[BBox]:
    """按竖直空白带把图区域拆分为单面板 bbox 列表（无法可靠拆分时返回 [原 bbox]）。

    学术论文常把 (left)/(right) 或多环境小图并排；整图喂给视觉模型会互相干扰。
    检测方法：低分辨率渲染后逐列统计平均暗度，跨整列全高的空白带即面板分隔。
    """
    png = render_region(pdf_path, bbox, dpi=split_dpi)
    img = Image.open(io.BytesIO(png)).convert("L")
    w, _ = img.size
    if w == 0:
        return [bbox]
    scale_pt_per_px = (bbox.x1 - bbox.x0) / w
    # 逐列平均暗度：先二值化（<200 视为墨迹），再 BOX 缩放到 (w,1) 等价于列内取均值
    binary = img.point(lambda v: 255 if v < 200 else 0)
    col_means = list(binary.resize((w, 1), Image.BOX).getdata())
    EMPTY_MEAN = 1.0  # 允许极轻微噪点

    segments: list[tuple[int, int]] = []
    start: int | None = None
    for i, mean in enumerate(col_means):
        inked = mean >= EMPTY_MEAN
        if inked and start is None:
            start = i
        elif not inked and start is not None:
            segments.append((start, i))
            start = None
    if start is not None:
        segments.append((start, w))

    min_panel_px = min_panel_pt / scale_pt_per_px
    # 宽度过小的片段（y 轴刻度数字条、轴标题等）反复并入间距更近的相邻段，绝不丢弃——
    # 丢了刻度数字，视觉模型就失去坐标标定，数值全错。
    merged: list[tuple[int, int]] = list(segments)
    while len(merged) > 1:
        i = min(range(len(merged)), key=lambda k: merged[k][1] - merged[k][0])
        if (merged[i][1] - merged[i][0]) >= min_panel_px:
            break
        gaps: list[tuple[float, int]] = []
        if i > 0:
            gaps.append((merged[i][0] - merged[i - 1][1], i - 1))
        if i + 1 < len(merged):
            gaps.append((merged[i + 1][0] - merged[i][1], i + 1))
        _, j = min(gaps)
        lo, hi = min(i, j), max(i, j)
        merged[lo] = (merged[lo][0], merged[hi][1])
        del merged[hi]
    if len(merged) < 2:
        return [bbox]

    # 相邻大段空隙足够宽才算真分隔，否则并回同面板
    panels: list[tuple[int, int]] = [merged[0]]
    for a, b in merged[1:]:
        gap_pt = (a - panels[-1][1]) * scale_pt_per_px
        if gap_pt >= min_gap_pt:
            panels.append((a, b))
        else:
            panels[-1] = (panels[-1][0], b)
    if len(panels) < 2:
        return [bbox]

    out: list[BBox] = []
    for a, b in panels:
        x0 = max(bbox.x0, bbox.x0 + a * scale_pt_per_px - 2.0)
        x1 = min(bbox.x1, bbox.x0 + b * scale_pt_per_px + 2.0)
        out.append(BBox(x0=x0, y0=bbox.y0, x1=x1, y1=bbox.y1, page=bbox.page))
    return out


async def extract_figure_from_region(
    gateway: ModelGateway,
    pdf_path: str | Path | bytes,
    region: FigureRegion,
    *,
    dpi: int = 300,
) -> list[FigureExtraction]:
    """裁剪图区域 → 自动拆分多面板 → 逐面板调 InternVL（vision 角色）→ 结构化结果列表。

    单面板图返回 1 个元素；多面板图每个面板独立抽取（prompt 中注明面板序号），
    比整图一次性抽取精度显著更高（跨面板串读是多序列误读的主因）。
    """
    panels = split_region_into_panels(pdf_path, region.bbox)
    results: list[FigureExtraction] = []
    total = len(panels)
    for idx, panel_bbox in enumerate(panels, start=1):
        panel_note = (
            f"注意：本图是原论文图（共 {total} 个并排面板）中的第 {idx} 个面板，"
            "只提取该面板内的内容，忽略面板外的图例。" if total > 1 else ""
        )
        png = render_region(pdf_path, panel_bbox, dpi=dpi)
        prompt = build_figure_prompt(region.caption, panel_note=panel_note)
        response = await gateway.vision_chat(prompt, images=[png], max_tokens=4096)
        try:
            extraction = parse_extraction(response.content)
        except (ValueError, json.JSONDecodeError):
            # InternVL 偶发先输出思考过程导致截断：以最强输出约束重试一次
            response = await gateway.vision_chat(
                prompt + "\n\n再次强调：直接输出 JSON 对象本身，第一个字符必须是 {，最后一个字符必须是 }，"
                "禁止任何思考过程、解释或代码围栏。",
                images=[png],
                max_tokens=4096,
            )
            extraction = parse_extraction(response.content)
        results.append(extraction)
    return results
