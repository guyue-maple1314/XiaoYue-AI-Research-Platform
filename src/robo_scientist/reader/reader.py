"""精读 agent：全文结构化精读，结论强制绑定经程序化校验的证据锚点（FR-12 / TR-6.2）。

流程：PDF 结构化文本（带页码标记）→ planner 模型抽取摘要/方法/数据集/指标/结论 →
逐条结论回原文校验锚点（quote 子串 / 引用编号 / 图表号），校验不过的结论直接丢弃。
因此 deep_read_paper 返回的 findings 满足"100% 结论带至少一个可溯源锚点"。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from robo_scientist.figure_pipeline.extract import loads_lenient_json
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.gateway.models import ModelRole
from robo_scientist.orchestrator.state import Evidence
from robo_scientist.pdf_parser import parse_pdf
from robo_scientist.pdf_parser.schemas import PdfDocument
from robo_scientist.reader.anchors import resolve_anchor
from robo_scientist.reader.schemas import DeepReadResult, Finding

READER_SYSTEM_PROMPT = """你是科研论文精读员。基于下方带页码标记的论文全文输出结构化精读结果（JSON）。
全文以 [[p0]]、[[p1]] ... 标记每页起始；引用形如 [12]；图表在"图注清单"中列出。

输出要求：
1. summary：3-5 句中文摘要（问题/方法/关键结果）。
2. method：中文方法概述（核心技术路线，150-300 字）。
3. datasets：论文使用的数据集/基准/环境名称列表（原文名称，不要翻译）。
4. metrics：论文报告的关键评估指标名称列表（含数值的定量结论放进 findings）。
5. limitations：作者自述或明显的局限性列表。
6. findings：5-12 条最重要的结论（方法要点、带数字的关键结果、对比结论）。每条结论必须带一个证据锚点 anchor：
   - {"kind": "page_quote", "page": 页码数字, "quote": "原文逐字片段"}：quote 必须从对应页【逐字复制】连续的 ≥15 个字符（允许跨标点但不得改写、翻译、缩写或拼凑），系统会回原文自动校验，编造的 quote 会导致该条结论被删除。
   - {"kind": "citation", "citation_number": 编号}：仅当结论依赖正文 [n] 引用的他人工作时使用，n 必须是正文中真实出现的编号。
   - {"kind": "figure", "figure_ref": "Figure N"}：仅当结论来自某张图且图注清单中存在该编号时使用。
   - 每条结论恰好一个锚点；无法找到可靠锚点的结论不要输出。带定量数字的结果类结论请用 page_quote 锚到报告该数字的原句，kind 设为 "metric"。
7. figures_referenced：findings 中实际引用的图表号列表（如 ["Figure 1"]）。

严格只输出 JSON，第一个字符必须是 {，最后一个字符必须是 }，禁止思考过程与 markdown 围栏。
JSON 字符串值内严禁出现英文半角双引号，需要引用/强调时一律用中文「」；字符串内不得有裸换行。schema：
{
  "title": "论文标题",
  "summary": "...",
  "method": "...",
  "datasets": ["..."],
  "metrics": ["..."],
  "limitations": ["..."],
  "figures_referenced": ["Figure 1"],
  "findings": [
    {"statement": "中文结论陈述", "kind": "claim|method|metric|limitation",
     "anchor": {"kind": "page_quote|citation|figure", "page": 0,
                "quote": "原文逐字片段", "citation_number": null, "figure_ref": ""}}
  ]
}"""

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.+?)\s*```", re.DOTALL)


def build_page_texts(doc: PdfDocument) -> dict[int, str]:
    """按页拼接完整 span 文本（供锚点校验，不截断）。"""
    pages: dict[int, list[str]] = {}
    for span in doc.spans:
        pages.setdefault(span.page, []).append(span.text)
    return {p: " ".join(parts) for p, parts in sorted(pages.items())}


def _references_start_index(doc: PdfDocument) -> int | None:
    for sec in doc.sections:
        if re.search(r"references|参考文献", sec.title.strip().lower()):
            return sec.start_span_index
    return None


def build_reading_text(doc: PdfDocument, *, max_chars: int = 40000) -> str:
    """带 [[pN]] 页码标记的阅读文本；默认剔除参考文献节并按字符预算截断中间页。

    注意：截断只作用于送模型的阅读文本；锚点校验始终用 build_page_texts 的完整页文本。
    """
    ref_start = _references_start_index(doc)
    body_spans = doc.spans[: ref_start] if ref_start is not None else doc.spans
    page_parts: dict[int, list[str]] = {}
    for span in body_spans:
        page_parts.setdefault(span.page, []).append(span.text)
    pages = {p: " ".join(parts) for p, parts in sorted(page_parts.items())}

    figure_hint_lines = [
        f"- {fr.caption.strip()}" for fr in doc.figure_regions if fr.caption
    ]
    figure_block = "图注清单：\n" + "\n".join(figure_hint_lines) + "\n\n" if figure_hint_lines else ""

    header = figure_block
    full = "".join(f"[[p{p}]] {text}\n" for p, text in pages.items())
    budget = max(8000, max_chars - len(header))
    if len(full) <= budget:
        return header + full

    # 超预算：首页（摘要/引言）与末页（结论）全文保留，中间页在预算内按比例截断
    page_nos = sorted(pages)
    first, last = page_nos[0], page_nos[-1]
    first_text = f"[[p{first}]] {pages[first]}\n"
    last_text = f"[[p{last}]] {pages[last]}\n"
    mids = [p for p in page_nos if p not in (first, last)]
    mid_total = sum(len(pages[p]) for p in mids)
    remain = max(0, budget - len(first_text) - len(last_text))
    chunks: list[str] = []
    for p in mids:
        n = int(len(pages[p]) / max(mid_total, 1) * remain)
        if n > 200:
            chunks.append(f"[[p{p}]] {pages[p][:n]}\n")
    return header + first_text + "".join(chunks) + last_text


def parse_deep_read_json(text: str) -> dict[str, Any]:
    """从模型回复解析 JSON（兼容代码围栏、漏逗号修复与截断补齐）。"""
    m = _JSON_FENCE_RE.search(text)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"未找到 JSON: {text[:200]}")
    body = text[start : end + 1]
    return loads_lenient_json(body)


async def deep_read_paper(
    gateway: ModelGateway,
    pdf_path: str | Path | bytes,
    paper_id: str,
    *,
    doc: PdfDocument | None = None,
    max_chars: int = 40000,
    max_tokens: int = 4096,
) -> DeepReadResult:
    """精读一篇论文，返回带 verified 锚点结论的 DeepReadResult。"""
    doc = doc or parse_pdf(pdf_path)
    page_texts = build_page_texts(doc)
    reading_text = build_reading_text(doc, max_chars=max_chars)

    prompt = (
        "请精读以下论文全文并输出结构化 JSON。\n\n"
        f"{reading_text}\n\n{READER_SYSTEM_PROMPT}"
    )
    # 精读是结构化抽取任务：显式关闭 thinking，否则思考链占满输出预算导致 JSON 缺失
    resp = await gateway.chat(
        [{"role": "user", "content": prompt}],
        role=ModelRole.PLANNER,
        temperature=0.2,
        max_tokens=max_tokens,
        thinking=False,
        purpose="deep-read",
    )
    try:
        payload = parse_deep_read_json(resp.content)
    except (ValueError, json.JSONDecodeError):
        # 偶发思考泄漏/截断：带最强格式约束重试一次
        resp = await gateway.chat(
            [{"role": "user", "content": prompt + "\n\n再次强调：禁止任何思考过程，直接输出 JSON 对象，第一个字符必须是 {。"}],
            role=ModelRole.PLANNER,
            temperature=0.2,
            max_tokens=max_tokens,
            thinking=False,
            use_cache=False,
            purpose="deep-read-retry",
        )
        payload = parse_deep_read_json(resp.content)

    raw_findings = payload.get("findings", [])
    verified_findings: list[Finding] = []
    dropped = 0
    for item in raw_findings:
        try:
            finding = Finding(**item)
        except Exception:  # noqa: BLE001 - 单条结论 schema 不合法不影响整篇
            dropped += 1
            continue
        resolved = resolve_anchor(finding.anchor, doc, page_texts)
        if resolved is None:
            dropped += 1
            continue
        verified_findings.append(finding.model_copy(update={"anchor": resolved}))

    figure_nums = {
        int(m.group(0))
        for f in verified_findings
        if f.anchor.kind == "figure"
        and (m := re.search(r"\d+", f.anchor.figure_ref or ""))
    }
    figures_referenced = [f"Figure {n}" for n in sorted(figure_nums)]
    return DeepReadResult(
        paper_id=paper_id,
        title=str(payload.get("title", "") or "")[:300],
        summary=str(payload.get("summary", "") or ""),
        method=str(payload.get("method", "") or ""),
        datasets=[str(d) for d in payload.get("datasets", []) if str(d).strip()][:30],
        metrics=[str(x) for x in payload.get("metrics", []) if str(x).strip()][:30],
        findings=verified_findings,
        limitations=[str(x) for x in payload.get("limitations", []) if str(x).strip()][:20],
        figures_referenced=figures_referenced or [str(x) for x in payload.get("figures_referenced", [])][:20],
        model=resp.model,
        dropped_findings=dropped,
    )


def findings_to_evidences(result: DeepReadResult) -> list[Evidence]:
    """精读结论 → 证据链 Evidence（全部 anchor_verified=True，供 evidence store/报告引用）。"""
    kind_map = {"claim": "text", "method": "method", "metric": "metric", "limitation": "text"}
    evidences: list[Evidence] = []
    for i, f in enumerate(result.findings, start=1):
        a = f.anchor
        evidences.append(
            Evidence(
                id=f"{result.paper_id}-ev{i}",
                paper_id=result.paper_id,
                claim=f.statement,
                quote=a.quote,
                kind="chart" if a.kind == "figure" else kind_map[f.kind],
                page=a.page,
                figure_ref=a.figure_ref or None,
                citation_number=a.citation_number,
                anchor_verified=True,
            )
        )
    return evidences
