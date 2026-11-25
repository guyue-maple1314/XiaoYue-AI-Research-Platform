"""ROS2 / Nav2 实验服务（T17，场景 B）。"""

from mcp_servers.ros_lab.backend import NavBackend, Ros2CliBackend, SimulatedNavBackend, get_backend
from mcp_servers.ros_lab.runner import NavRunner, expand_spec, render_summary_md
from mcp_servers.ros_lab.schemas import NavBatch, NavEpisodeResult, NavSpec
from mcp_servers.ros_lab.service import RosLabService

__all__ = [
    "NavBackend",
    "NavBatch",
    "NavEpisodeResult",
    "NavRunner",
    "NavSpec",
    "Ros2CliBackend",
    "RosLabService",
    "SimulatedNavBackend",
    "expand_spec",
    "get_backend",
    "render_summary_md",
]
