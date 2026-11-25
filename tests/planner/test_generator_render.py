"""假设/方案生成器（FakeGateway 驱动）与 Markdown 渲染、state 投影测试。"""

from __future__ import annotations

import json

import pytest

from robo_scientist.orchestrator.state import Evidence
from robo_scientist.planner.design import generate_design
from robo_scientist.planner.hypothesis import generate_hypotheses
from robo_scientist.planner.render import render_design, render_hypothesis
from tests.planner.test_power_validator import make_dsl, make_hypothesis


class _Resp:
    def __init__(self, content: str) -> None:
        self.content = content


class FakeGateway:
    def __init__(self, content: str) -> None:
        self._content = content

    async def chat(self, messages, **kwargs):
        return _Resp(self._content)


def _evidence(eid: str, claim: str) -> Evidence:
    return Evidence(id=eid, paper_id="ppo", claim=claim, kind="metric", page=5, anchor_verified=True)


def test_render_contains_key_sections():
    md = render_design(make_dsl())
    assert "实验方案 EXP-1" in md
    assert "baseline" in md and "count-bonus" in md
    assert "intrinsic_coef" in md
    assert "mannwhitneyu" in md
    assert "停止条件" in md
    hm = render_hypothesis(make_hypothesis())
    assert "H1" in hm and "可证伪判据" in hm and "ev1" in hm


def test_state_spec_projection():
    spec = make_dsl().to_state_spec()
    assert spec.id == "EXP-1"
    assert spec.env_id == "MiniGrid-DoorKey-5x5-v0"
    assert spec.parameters["intrinsic_coef"] == 0.01  # 取首个处理臂参数
    assert len(spec.seeds) == 8


@pytest.mark.asyncio
async def test_generate_hypotheses_filters_ghost_evidence():
    payload = {
        "hypotheses": [
            {
                "id": "H1", "statement": "s1", "null_hypothesis": "h0-1",
                "independent_variables": ["clip_eps"], "dependent_variables": ["mean_return"],
                "controlled_variables": ["lr"], "expected_effect": "提升",
                "falsification_criteria": "p>0.05 拒绝", "evidence_ids": ["ev1"],
                "rationale": "r", "priority": 7,
            },
            {
                "id": "H2", "statement": "s2", "null_hypothesis": "h0-2",
                "independent_variables": ["lr"], "dependent_variables": ["mean_return"],
                "controlled_variables": [], "expected_effect": "提升",
                "falsification_criteria": "p>0.05 拒绝", "evidence_ids": ["ev-ghost"],
                "rationale": "r", "priority": 9,  # 分高但证据幻觉，必须被丢弃
            },
        ]
    }
    gw = FakeGateway(json.dumps(payload, ensure_ascii=False))
    hs, dropped = await generate_hypotheses(
        gw, "PPO clip 敏感性", [_evidence("ev1", "eps=0.2 得分 0.82")]
    )
    assert [h.id for h in hs] == ["H1"]
    assert len(dropped) == 1 and "H2" in dropped[0]


@pytest.mark.asyncio
async def test_generate_design_parses_and_backfills_power():
    dsl_dict = make_dsl(n_seeds=8).model_dump()
    dsl_dict["power"]["suggested_repeats"] = 0  # 模型漏算 → 服务端公式回填
    gw = FakeGateway(json.dumps(dsl_dict, ensure_ascii=False))
    dsl = await generate_design(gw, make_hypothesis(), [_evidence("ev1", "x")])
    assert dsl.env_id.startswith("MiniGrid")
    assert dsl.power.suggested_repeats >= 3
    assert len(dsl.arms) == 2
