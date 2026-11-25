# ROS2 场景镜像（T17）

- 基础镜像：`osrf/ros:humble-desktop-full`（含 Gazebo / rviz2）
- 额外安装：`ros-humble-navigation2`、`ros-humble-nav2-bringup`、`ros-humble-turtlebot3*`
- 入口：`entrypoint.sh` 加载 ROS 环境；`GAZEBO_HEADLESS=1` 支持无显示器运行
- 资源：建议 4 vCPU / 8GB+ RAM；GPU 可选（软件渲染亦可）

## 构建与运行（Linux）

```bash
docker build -f docker/ros2/Dockerfile -t robo-scientist-ros2:dev .
docker compose --profile ros2 up        # 仅启动 ros2-lab，不影响 core
docker compose --profile core up        # 仅启动 core（api + sandbox）
```

## 导航矩阵

容器内执行（真实后端）：

```bash
python -c "
from mcp_servers.ros_lab import NavSpec, RosLabService
import asyncio
spec = NavSpec(exp_id='EXP-nav-dwb-mppi', planners=['DWB','MPPI'],
               obstacle_density=[0.0, 0.3], episodes=5, backend='ros2')
print(asyncio.run(RosLabService('data/runs_ros').run_matrix(spec)).n_success)
"
```

`ros2` 后端依赖 `ros2`/`gz` 可执行文件与 `robo_nav_bench` launch 包
（`nav_episode.launch.py` 输出 `NAV_METRIC success=.. path_length=.. collisions=.. duration_sec=..`）。
Windows/无 ROS 环境请使用 `backend="simulated"`（确定性模拟，用于代码路径验证与演示兜底）。

## 状态（如实登记）

- 镜像骨架与模拟后端已完成并有测试覆盖；
- **TR-17.1（2 规划器 × 2 障碍密度 × ≥5 episodes 在 Linux 机器跑通）尚未执行**：
  本机为 Windows 且未安装 Docker/ROS2，需在 Linux 云主机上构建镜像后运行并留存产物。
