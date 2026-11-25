"""ROS Lab MCP Server 入口（stdio）：导航矩阵执行与指标读取。"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from mcp_servers.ros_lab.schemas import NavSpec
from mcp_servers.ros_lab.service import RosLabService

TOOL_NAMES = ("run_navigation_matrix", "collect_metrics", "capture_view")


def create_server(service: RosLabService) -> MCPServer:
    mcp = MCPServer(
        name="robo-ros-lab",
        version="0.1.0",
        description="RoboScientist ROS2/Nav2 实验 MCP：规划器 × 障碍密度 × episodes 导航矩阵"
                    "（DWB/MPPI），统一产物 success_rate/path_length/collisions/duration。",
    )

    @mcp.tool()
    async def run_navigation_matrix(spec_json: str) -> dict:
        """按 NavSpec（JSON）跑导航矩阵；backend=simulated 可离线运行，ros2 需 Linux+Gazebo。"""
        spec = NavSpec.model_validate_json(spec_json)
        batch = await service.run_matrix(spec)
        return batch.model_dump()

    @mcp.tool()
    def collect_metrics(exp_id: str) -> dict:
        """读取已落盘矩阵指标（summary.json + episodes.csv），返回 found=False 表示不存在。"""
        return service.collect_metrics(exp_id)

    @mcp.tool()
    def capture_view(exp_id: str) -> dict:
        """返回矩阵可视化产物（模拟后端为成功率图；真实后端接入 rviz/Gazebo 截图/录像）。"""
        return service.capture_view(exp_id)

    return mcp


def main() -> None:
    service = RosLabService()
    create_server(service).run("stdio")


if __name__ == "__main__":
    main()
