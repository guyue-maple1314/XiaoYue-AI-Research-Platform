"""RL Lab MCP Server 入口（MCP 2.x MCPServer，stdio transport）。

启动：
    python -m mcp_servers.rl_lab.server
契约：输入为 T7 产出的 ExperimentDSL（JSON），输出统一产物 schema
（metrics.json/curves.csv/figure.png/logs.txt/config.json + summary.*）。
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from mcp_servers.rl_lab.service import RLLabService, expand_dsl, render_summary_md
from mcp_servers.rl_lab.templates import list_templates
from robo_scientist.planner.schemas import ExperimentDSL

TOOL_NAMES = (
    "run_experiment",
    "plan_experiment",
    "get_run_summary",
    "list_experiment_templates",
)


def create_server(service: RLLabService) -> MCPServer:
    mcp = MCPServer(
        name="robo-rl-lab",
        version="0.1.0",
        description="RoboScientist RL 实验 MCP：实验 DSL → Gymnasium/MiniGrid 批量训练（PPO/A2C/DQN）"
                    "→ 统一产物 schema（metrics/curves/figure/logs）+ 聚合摘要。",
    )

    @mcp.tool()
    async def run_experiment(
        dsl_json: str,
        eval_episodes: int = 20,
        seeds_override: list[int] | None = None,
        timesteps_override: int = 0,
        keep_model: bool = True,
    ) -> dict:
        """按实验 DSL（JSON）批量训练全部（臂 × 种子）并返回聚合结果。

        dsl_json：T7 ExperimentDSL 的 JSON 文本；seeds_override 用于演示降本（覆盖种子列表）；
        timesteps_override>0 时覆盖预算步数。产物落盘 data/runs/<exp_id>/。
        """
        dsl = ExperimentDSL.model_validate_json(dsl_json)
        batch = await service.run_dsl(
            dsl,
            seeds_override=seeds_override,
            timesteps_override=timesteps_override or None,
            eval_episodes=eval_episodes,
            keep_model=keep_model,
        )
        payload = batch.model_dump()
        payload["summary_md"] = render_summary_md(batch, dsl)
        return payload

    @mcp.tool()
    def plan_experiment(
        dsl_json: str,
        seeds_override: list[int] | None = None,
        timesteps_override: int = 0,
    ) -> dict:
        """干跑：仅展开 run 矩阵（臂 × 种子）与预算估算，不执行训练。"""
        dsl = ExperimentDSL.model_validate_json(dsl_json)
        specs = expand_dsl(
            dsl,
            seeds_override=seeds_override,
            timesteps_override=timesteps_override or None,
        )
        return {
            "exp_id": dsl.id,
            "n_runs": len(specs),
            "run_keys": [s.run_key for s in specs],
            "estimated_timesteps": sum(s.total_timesteps for s in specs),
        }

    @mcp.tool()
    def get_run_summary(exp_id: str) -> dict:
        """读取已落盘的实验摘要（summary.json）；不存在时返回 found=False。"""
        path = service.out_root / exp_id / "summary.json"
        if not path.exists():
            return {"found": False, "exp_id": exp_id}
        data = json.loads(path.read_text(encoding="utf-8"))
        data["found"] = True
        return data

    @mcp.tool()
    def list_experiment_templates(category: str = "") -> list[dict]:
        """实验模板库（reward/exploration/memory/hyperparameter/curriculum），供方案组合。"""
        return list_templates(category)

    return mcp


def main() -> None:
    service = RLLabService()
    server = create_server(service)
    server.run("stdio")


if __name__ == "__main__":
    main()