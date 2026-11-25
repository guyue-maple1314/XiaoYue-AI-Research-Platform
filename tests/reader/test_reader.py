"""精读 agent 测试：阅读文本构建、JSON 容错解析、端到端锚点过滤（TR-6.2 核心性质）。"""

from __future__ import annotations

import json

import pytest

from robo_scientist.pdf_parser import parse_pdf
from robo_scientist.reader.reader import (
    build_page_texts,
    build_reading_text,
    deep_read_paper,
    findings_to_evidences,
    parse_deep_read_json,
)


class _Resp:
    def __init__(self, content: str, model: str = "fake-planner") -> None:
        self.content = content
        self.model = model


class FakeGateway:
    """只实现 deep_read_paper 用到的 chat 接口；按脚本返回内容。"""

    def __init__(self, content: str) -> None:
        self._content = content
        self.calls: list[dict] = []

    async def chat(self, messages, **kwargs):
        self.calls.append(kwargs)
        return _Resp(self._content)


def test_page_texts_and_reading_text(sample_pdf):
    doc = parse_pdf(sample_pdf)
    page_texts = build_page_texts(doc)
    assert set(page_texts) == {0, 1}
    reading = build_reading_text(doc)
    assert "[[p0]]" in reading
    assert "图注清单" in reading and "Training curves of PPO" in reading
    # 参考文献节不进入模型阅读上下文（省 token、防误引）
    assert "arXiv:1707.06347" not in reading


def test_parse_json_variants():
    payload = {"summary": "s", "findings": []}
    assert parse_deep_read_json(f"```json\n{json.dumps(payload)}\n```")["summary"] == "s"
    # 对象间漏逗号
    broken = '{"summary": "s", "findings": [{"statement": "a"}{"statement": "b"}]}'
    out = parse_deep_read_json(broken)
    assert len(out["findings"]) == 2
    with pytest.raises(ValueError):
        parse_deep_read_json("no json here")


def _payload_with_findings():
    return {
        "title": "Proximal Policy Optimization",
        "summary": "PPO 提出 clipped surrogate。",
        "method": "交替采样与优化截断代理目标。",
        "datasets": ["MuJoCo"],
        "metrics": ["mean return"],
        "limitations": ["仅在连续控制验证"],
        "findings": [
            {
                "statement": "截断代理目标是核心贡献。",
                "kind": "method",
                "anchor": {
                    "kind": "page_quote",
                    "page": 0,
                    "quote": "The clipped surrogate objective is the core contribution",
                },
            },
            {
                "statement": "方法建立在 GAE 之上。",
                "kind": "claim",
                "anchor": {"kind": "citation", "citation_number": 2},
            },
            {
                "statement": "训练曲线见图 1。",
                "kind": "metric",
                "anchor": {"kind": "figure", "figure_ref": "Figure 1"},
            },
            {
                "statement": "模型在火星数据上提升 900%。",
                "kind": "claim",
                "anchor": {
                    "kind": "page_quote",
                    "page": 0,
                    "quote": "This sentence does not exist anywhere in the paper at all",
                },
            },
        ],
    }


@pytest.mark.asyncio
async def test_deep_read_filters_unanchored_findings(sample_pdf):
    gw = FakeGateway(json.dumps(_payload_with_findings(), ensure_ascii=False))
    result = await deep_read_paper(gw, sample_pdf, paper_id="ppo")

    # 3 条锚点有效，1 条编造 quote 被丢弃
    assert len(result.findings) == 3
    assert result.dropped_findings == 1
    # TR-6.2：保留下来的结论 100% 带 verified 锚点
    assert all(f.anchor.verified for f in result.findings)
    assert result.figures_referenced == ["Figure 1"]
    kinds = {f.anchor.kind for f in result.findings}
    assert kinds == {"page_quote", "citation", "figure"}
    # 调用参数：低温度、planner 角色
    assert gw.calls[0]["temperature"] == 0.2
    assert result.model == "fake-planner"

    evidences = findings_to_evidences(result)
    assert len(evidences) == 3
    assert all(e.anchor_verified for e in evidences)
    by_kind = {e.kind for e in evidences}
    assert by_kind == {"method", "text", "chart"}
    fig_ev = next(e for e in evidences if e.kind == "chart")
    assert fig_ev.figure_ref == "Figure 1" and fig_ev.page == 0
    cite_ev = next(e for e in evidences if e.citation_number == 2)
    assert cite_ev.quote  # 引用锚点回填上下文片段
    assert [e.id for e in evidences] == ["ppo-ev1", "ppo-ev2", "ppo-ev3"]


@pytest.mark.asyncio
async def test_deep_read_all_fabricated_yields_zero_findings(sample_pdf):
    payload = _payload_with_findings()
    payload["findings"] = payload["findings"][3:]  # 只剩编造那条
    gw = FakeGateway(json.dumps(payload, ensure_ascii=False))
    result = await deep_read_paper(gw, sample_pdf, paper_id="ppo")
    assert result.findings == []
    assert result.dropped_findings == 1
    assert findings_to_evidences(result) == []
