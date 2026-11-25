"""T17 测试：导航矩阵（模拟后端）、产物齐备、确定性、服务层、ROS2 不可用报错、profile 隔离。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from mcp_servers.ros_lab import (
    NavRunner,
    NavSpec,
    Ros2CliBackend,
    RosLabService,
    SimulatedNavBackend,
)

ROOT = Path(__file__).resolve().parents[3]


def _spec(**over) -> NavSpec:
    base = dict(
        exp_id="EXP-nav-dwb-mppi",
        planners=["DWB", "MPPI"],
        obstacle_density=[0.0, 0.3],
        episodes=5,
        seed=0,
    )
    base.update(over)
    return NavSpec(**base)


async def test_matrix_runs_and_artifacts(tmp_path: Path) -> None:
    """TR-17.1 的代码路径：2 规划器 × 2 密度 × 5 episodes = 20 例，产物齐备。"""
    batch = await NavRunner(
        out_root=tmp_path, backend=SimulatedNavBackend()
    ).run(_spec())
    assert batch.n_runs == 20
    assert 0 < batch.n_success < 20  # 存在成功与失败，成功率可区分
    out = tmp_path / "EXP-nav-dwb-mppi"
    for name in ("spec.json", "episodes.csv", "summary.json", "summary.md", "figure.png"):
        assert (out / name).exists(), f"缺少产物 {name}"
    data = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert len(data["metrics"]["cells"]) == 4
    assert {"DWB@d0.0", "MPPI@d0.3"} <= set(data["metrics"]["cells"])
    assert "成功率" in (out / "summary.md").read_text(encoding="utf-8")


async def test_deterministic_and_density_effect(tmp_path: Path) -> None:
    spec = _spec()
    b1 = await NavRunner(out_root=tmp_path / "a", backend=SimulatedNavBackend()).run(spec)
    b2 = await NavRunner(out_root=tmp_path / "b", backend=SimulatedNavBackend()).run(spec)
    assert [r.success for r in b1.results] == [r.success for r in b2.results]
    assert [r.path_length for r in b1.results] == [r.path_length for r in b2.results]

    dense = await NavRunner(
        out_root=tmp_path / "c", backend=SimulatedNavBackend()
    ).run(_spec(obstacle_density=[0.0, 0.6], episodes=20))
    cells = dense.metrics["cells"]
    low = [v["success_rate"] for k, v in cells.items() if k.endswith("d0.0")]
    high = [v["success_rate"] for k, v in cells.items() if k.endswith("d0.6")]
    assert sum(low) / len(low) > sum(high) / len(high)  # 障碍更密 → 成功率更低


async def test_service_metrics_and_capture(tmp_path: Path) -> None:
    service = RosLabService(tmp_path)
    batch = await service.run_matrix(_spec(episodes=2))
    assert batch.n_runs == 8
    metrics = service.collect_metrics("EXP-nav-dwb-mppi")
    assert metrics["found"] is True
    assert metrics["episodes_csv"].endswith("episodes.csv")
    assert "导航矩阵摘要" in metrics["summary_md"]
    view = service.capture_view("EXP-nav-dwb-mppi")
    assert view["found"] is True and Path(view["figure"]).exists()
    assert service.collect_metrics("EXP-missing")["found"] is False


def test_ros2_backend_reports_unavailable(tmp_path: Path) -> None:
    backend = Ros2CliBackend()
    if backend.available():  # pragma: no cover - Linux + ROS2 环境
        pytest.skip("本机已安装 ROS2，跳过不可用分支")
    with pytest.raises(RuntimeError, match="ROS2/Gazebo 不可用"):
        backend.run_episode(_spec(), "DWB", 0.0, 0, tmp_path)


def test_docker_profile_isolation() -> None:
    """TR-17.2（静态校验）：ros2 profile 独立，core 不依赖 ros2 服务。"""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert services["ros2-lab"]["profiles"] == ["ros2"]
    assert services["api"]["profiles"] == ["core"]
    assert services["sandbox"]["profiles"] == ["core"]
    assert "ros2-lab" not in (services["api"].get("depends_on") or [])
    assert "ros2-lab" not in (services["sandbox"].get("depends_on") or [])
    assert (ROOT / "docker" / "ros2" / "Dockerfile").exists()
    assert (ROOT / "docker" / "ros2" / "entrypoint.sh").exists()
