"""图表抽数流水线测试：prompt 模板 + JSON 解析（模型调用由 gateway 测试覆盖）。"""

from __future__ import annotations

import json

import pytest

from robo_scientist.figure_pipeline.extract import (
    build_figure_prompt,
    escape_inner_quotes,
    loads_lenient_json,
    parse_extraction,
)


def test_lenient_json_tolerates_raw_control_characters():
    """模型常在字符串值里直出裸换行/制表符，严格 json.loads 会报 Invalid control character。"""
    body = '{\n  "figure_type": "line",\n  "notes": "第一行\n第二行\t带制表符",\n  "series": [],\n  "confidence": 0.5\n}'
    payload = loads_lenient_json(body)
    assert payload["figure_type"] == "line"
    assert "第一行" in payload["notes"] and "第二行" in payload["notes"]


def test_prompt_contains_caption_and_schema():
    prompt = build_figure_prompt("Figure 1: Training curves.")
    assert "Figure 1: Training curves." in prompt
    assert "figure_type" in prompt
    assert "series" in prompt


def test_parse_clean_json():
    text = (
        '{"figure_type": "line", "title": "Reward", "x_label": "Steps", '
        '"x_unit": "", "y_label": "Return", "y_unit": "", '
        '"x_min": 0, "x_max": 1000000, "y_min": 0, "y_max": 1, '
        '"series": [{"name": "PPO", "color": "blue", '
        '"points": [{"x": 0, "y": 0.0}, {"x": 1000000, "y": 0.92}]}], '
        '"confidence": 0.9, "notes": ""}'
    )
    ext = parse_extraction(text)
    assert ext.figure_type == "line"
    assert ext.title == "Reward"
    assert ext.x_label == "Steps"
    assert ext.y_max == 1
    assert len(ext.series) == 1
    assert ext.series[0].name == "PPO"
    assert ext.series[0].points[1].y == 0.92
    assert ext.confidence == 0.9


def test_parse_code_fenced_json():
    text = "Here is the result:\n```json\n{\"figure_type\": \"bar\", \"title\": \"Accuracy\", \"series\": [], \"confidence\": 0.8}\n```\nDone."
    ext = parse_extraction(text)
    assert ext.figure_type == "bar"
    assert ext.title == "Accuracy"


def test_parse_no_json_raises():
    with pytest.raises(ValueError):
        parse_extraction("I cannot read the chart clearly.")


def test_parse_malformed_json_raises():
    with pytest.raises(json.JSONDecodeError):
        parse_extraction("{not json}")


def test_escape_inner_quotes_in_chinese_text():
    # 中文模型在字符串值内写强调引号（"无效应"），严格解析必失败，修复层转义后可读
    broken = '{"figure_type": "line", "notes": "若检验显示"无效应"则拒绝 H1", "confidence": 0}'
    payload = json.loads(escape_inner_quotes(broken))
    assert payload["notes"] == '若检验显示"无效应"则拒绝 H1'
    # 端到端：宽松解析链路同样能吃下
    assert parse_extraction(broken).figure_type == "line"
    # 正常 JSON 不被改动
    fine = '{"a": "x", "b": [1, 2]}'
    assert json.loads(escape_inner_quotes(fine)) == {"a": "x", "b": [1, 2]}
