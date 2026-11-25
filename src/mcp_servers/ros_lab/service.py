"""ROS2 实验 MCP 服务（T17）：导航矩阵 → 统一产物 schema（接 T11 统计）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp_servers.ros_lab.backend import get_backend
from mcp_servers.ros_lab.runner import NavRunner, render_summary_md
from mcp_servers.ros_lab.schemas import NavBatch, NavSpec


class RosLabService:
    def __init__(self, out_root: str | Path | None = None) -> None:
        self.out_root = Path(out_root or "data/runs_ros")

    async def run_matrix(
        self, spec: NavSpec, *, backend: str = "", on_episode_done: Any = None
    ) -> NavBatch:
        name = backend or spec.backend
        runner = NavRunner(out_root=self.out_root, backend=get_backend(name))
        return await runner.run(spec, on_episode_done=on_episode_done)

    def collect_metrics(self, exp_id: str) -> dict[str, Any]:
        """读取已落盘的矩阵指标（summary.json / episodes.csv），供统计与报告。"""
        out = self.out_root / exp_id
        summary_path = out / "summary.json"
        if not summary_path.exists():
            return {"found": False, "exp_id": exp_id}
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        data["found"] = True
        data["episodes_csv"] = str(out / "episodes.csv")
        data["summary_md"] = render_summary_md(NavBatch.model_validate(data))
        return data

    def capture_view(self, exp_id: str) -> dict[str, Any]:
        """返回矩阵可视化图（rviz/Gazebo 录像在真实后端接入后补；模拟后端为成功率图）。"""
        out = self.out_root / exp_id
        figure = out / "figure.png"
        if not figure.exists():
            return {"found": False, "exp_id": exp_id}
        return {"found": True, "exp_id": exp_id, "figure": str(figure)}
