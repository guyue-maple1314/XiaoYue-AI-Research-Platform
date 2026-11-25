"""导航后端（T17）：模拟后端（离线确定性）+ ROS2 CLI 后端（需 Linux + Gazebo）。

设计：后端只负责「跑一个 episode 并返回四项指标」，矩阵展开/落盘/统计由 runner 负责。
- SimulatedNavBackend：确定性哈希伪随机，用于 Windows/CI 的代码路径验证与演示兜底；
- Ros2CliBackend：真实 Gazebo/Nav2 执行入口（本机无 ROS2 时明确报错，不伪造结果）。
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Any, Protocol

from mcp_servers.ros_lab.schemas import NavEpisodeResult, NavSpec


def _unit(*parts: Any) -> float:  # noqa: ANN401
    """确定性 0–1 伪随机（跨平台稳定，不依赖 random 状态）。"""
    raw = "|".join(str(p) for p in parts)
    h = int(hashlib.md5(raw.encode("utf-8")).hexdigest()[:8], 16)
    return h / 0xFFFFFFFF


class NavBackend(Protocol):
    name: str

    def available(self) -> bool: ...

    def run_episode(
        self, spec: NavSpec, planner: str, density: float, episode: int, out_dir: Path
    ) -> NavEpisodeResult: ...


class SimulatedNavBackend:
    """离线确定性模拟：规划器基准成功率 × 障碍密度惩罚。"""

    name = "simulated"

    #: 规划器基准成功率（DWB 保守稳健；MPPI 激进但遇障碍更敏感）
    BASE = {"DWB": 0.92, "MPPI": 0.86}
    DENSITY_PENALTY = {"DWB": 0.55, "MPPI": 0.40}

    def available(self) -> bool:
        return True

    def run_episode(
        self, spec: NavSpec, planner: str, density: float, episode: int, out_dir: Path
    ) -> NavEpisodeResult:
        u = _unit(spec.exp_id, spec.seed, planner, density, episode)
        p_success = max(
            0.05, self.BASE.get(planner, 0.85) - self.DENSITY_PENALTY.get(planner, 0.5) * density
        )
        success = u < p_success
        path_length = round(7.5 + density * 5.0 + (u - 0.5) * 1.6, 3)
        collisions = 0 if success else 1 + int(u * 10) % 3
        duration = round(38.0 + density * 22.0 + u * 18.0 + (0 if success else 30.0), 2)
        out_dir.mkdir(parents=True, exist_ok=True)
        log = out_dir / f"{planner.lower()}_d{density:.2f}_e{episode}.log"
        log.write_text(
            f"backend=simulated planner={planner} density={density} episode={episode}\n"
            f"success={success} path_length={path_length} collisions={collisions} "
            f"duration_sec={duration}\n",
            encoding="utf-8",
        )
        return NavEpisodeResult(
            planner=planner,
            obstacle_density=density,
            episode=episode,
            success=success,
            path_length=path_length,
            collisions=collisions,
            duration_sec=duration,
            artifacts={"log": str(log)},
        )


class Ros2CliBackend:
    """真实 ROS2 + Gazebo 执行（Linux 容器内）：调用 `ros2 launch` + 指标采集脚本。"""

    name = "ros2"

    def __init__(self, timeout_sec: float = 300.0) -> None:
        self.timeout_sec = timeout_sec

    def available(self) -> bool:
        return shutil.which("ros2") is not None and shutil.which("gz") is not None

    def run_episode(
        self, spec: NavSpec, planner: str, density: float, episode: int, out_dir: Path
    ) -> NavEpisodeResult:
        if not self.available():
            raise RuntimeError(
                "ROS2/Gazebo 不可用：真实导航矩阵需在 Linux 容器内执行 "
                "（docker compose --profile ros2 up，见 docker/ros2/README.md）；"
                "Windows 本地请使用 backend='simulated'。"
            )
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            "ros2", "launch", "robo_nav_bench", "nav_episode.launch.py",
            f"world:={spec.world}", f"planner:={planner}",
            f"obstacle_density:={density}", f"seed:={spec.seed + episode}",
            f"max_time_sec:={spec.max_time_sec}",
        ]
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=self.timeout_sec, check=False
        )
        log = out_dir / f"{planner.lower()}_d{density:.2f}_e{episode}.log"
        log.write_text((proc.stdout or "") + (proc.stderr or ""), encoding="utf-8")
        if proc.returncode != 0:
            return NavEpisodeResult(
                planner=planner, obstacle_density=density, episode=episode, success=False,
                path_length=0.0, collisions=0, duration_sec=self.timeout_sec,
                artifacts={"log": str(log)},
            )
        metrics = _parse_metrics(proc.stdout)
        return NavEpisodeResult(
            planner=planner, obstacle_density=density, episode=episode,
            success=bool(metrics.get("success", 0)), path_length=float(metrics.get("path_length", 0)),
            collisions=int(metrics.get("collisions", 0)),
            duration_sec=float(metrics.get("duration_sec", 0)), artifacts={"log": str(log)},
        )


def _parse_metrics(stdout: str) -> dict[str, float]:
    """从 launch 输出解析 `NAV_METRIC key=value` 行。"""
    out: dict[str, float] = {}
    for line in stdout.splitlines():
        if "NAV_METRIC" not in line:
            continue
        for token in line.split()[1:]:
            if "=" in token:
                k, v = token.split("=", 1)
                try:
                    out[k] = float(v)
                except ValueError:
                    continue
    return out


def get_backend(name: str) -> NavBackend:
    return Ros2CliBackend() if name == "ros2" else SimulatedNavBackend()
