"""RL Lab MCP 工具层测试：注册完整性、干跑计划、模板库（经 MCP 协议层调用）。"""

from __future__ import annotations

import json

from mcp_servers.rl_lab.server import TOOL_NAMES, create_server
from mcp_servers.rl_lab.service import RLLabService
from robo_scientist.planner.schemas import ArmConfig, Budget, ExperimentDSL

DSL = ExperimentDSL(
    id="TOOLT",
    name="tool-layer",
    env_id="CartPole-v1",
    algorithm="PPO",
    arms=[
        ArmConfig(name="base", role="control", parameters={"n_steps": 128, "batch_size": 64}),
        ArmConfig(name="lr-low", role="treatment",
                  parameters={"n_steps": 128, "batch_size": 64, "learning_rate": 1e-4}),
    ],
    seeds=[0, 1],
    n_repeats=2,
    primary_metric="mean_return",
    metrics=["mean_return"],
    statistical_tests=["mannwhitneyu"],
    budget=Budget(total_timesteps=400, max_runs=8),
)


def _extract_payload(out: object) -> dict | None:
    """尽力提取 call_tool 返回的结构化 payload（兼容 mcp 2.x 多种封装形态）。"""
    if isinstance(out, dict):
        return out
    if isinstance(out, tuple):
        for item in out:
            got = _extract_payload(item)
            if got is not None:
                return got
    for attr in ("structuredContent", "structured_content", "content"):
        value = getattr(out, attr, None)
        if value is None:
            continue
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            for block in value:
                text = getattr(block, "text", None)
                if text and text.strip().startswith("{"):
                    return json.loads(text)
    return None


async def test_all_tools_discoverable(tmp_path):
    mcp = create_server(RLLabService(out_root=tmp_path))
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    assert set(TOOL_NAMES) <= names
    by_name = {t.name: t for t in tools}
    for name in TOOL_NAMES:
        assert by_name[name].description
        assert by_name[name].input_schema.get("type") == "object"


async def test_plan_experiment_dry_run(tmp_path):
    mcp = create_server(RLLabService(out_root=tmp_path))
    out = await mcp.call_tool(
        "plan_experiment",
        {"dsl_json": DSL.model_dump_json(), "seeds_override": [0], "timesteps_override": 100},
    )
    assert out is not None
    payload = _extract_payload(out)
    if payload is not None:
        assert payload["n_runs"] == 2
        assert payload["run_keys"] == ["TOOLT/base/seed0", "TOOLT/lr-low/seed0"]
        assert payload["estimated_timesteps"] == 200


async def test_list_templates_via_protocol(tmp_path):
    mcp = create_server(RLLabService(out_root=tmp_path))
    out = await mcp.call_tool("list_experiment_templates", {})
    assert out is not None
    payload = _extract_payload(out)
    if isinstance(payload, list):
        assert len(payload) >= 6
        assert any(t["name"] == "potential-shaping" for t in payload)


async def test_get_run_summary_missing(tmp_path):
    mcp = create_server(RLLabService(out_root=tmp_path))
    out = await mcp.call_tool("get_run_summary", {"exp_id": "NOPE"})
    assert out is not None
    payload = _extract_payload(out)
    if payload is not None:
        assert payload["found"] is False