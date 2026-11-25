"""ROS2/Nav2 实验数据契约（T17）：导航矩阵规格、单 episode 结果与批量产物。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

PlannerName = Literal["DWB", "MPPI"]


class NavSpec(BaseModel):
    """一次导航矩阵实验规格（规划器 × 障碍密度 × episodes）。"""

    exp_id: str
    world: str = "turtlebot3_world"
    planners: list[str] = Field(default_factory=lambda: ["DWB", "MPPI"])
    obstacle_density: list[float] = Field(default_factory=lambda: [0.0, 0.3])
    episodes: int = 5
    seed: int = 0
    max_time_sec: float = 120.0
    robot_model: str = "waffle"
    backend: Literal["simulated", "ros2"] = "simulated"


class NavEpisodeResult(BaseModel):
    planner: str
    obstacle_density: float
    episode: int
    success: bool
    path_length: float
    collisions: int
    duration_sec: float
    artifacts: dict[str, str] = Field(default_factory=dict)


class NavBatch(BaseModel):
    exp_id: str
    backend: str
    n_runs: int
    n_success: int
    duration_sec: float
    results: list[NavEpisodeResult] = Field(default_factory=list)
    summary_dir: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
