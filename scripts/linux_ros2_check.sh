#!/usr/bin/env bash
# ROS2 场景容器自检（T17）：验证镜像/ROS 环境，并在容器内跑通沙盘矩阵（simulated）。
# 真实 Gazebo 矩阵（TR-17.1）还需 robo_nav_bench launch 包，见 docker/ros2/README.md。
# 用法：bash scripts/linux_ros2_check.sh
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

echo "== 构建 ros2 镜像（仅 ros2 profile） =="
docker compose --profile ros2 build ros2-lab || exit 1

echo "== 容器内 ROS 环境 =="
docker compose --profile ros2 run --rm ros2-lab bash -lc \
  'echo ROS_DISTRO=$ROS_DISTRO; which ros2 gz || true; ros2 pkg list 2>/dev/null | grep -E "nav2|turtlebot3" | head -5' || exit 1

echo "== 容器内运行导航矩阵（simulated 后端，20 例） =="
docker compose --profile ros2 run --rm ros2-lab bash -lc \
  'python3 scripts/try_ros_lab.py --backend simulated --episodes 10 --out data/runs_ros' || exit 1

echo "== 真实矩阵前置检查 =="
docker compose --profile ros2 run --rm ros2-lab bash -lc \
  'ros2 pkg list | grep -q robo_nav_bench && echo "✓ robo_nav_bench 已存在" || echo "✗ 缺少 robo_nav_bench（真实矩阵需先实现该 launch 包）"'

echo "✓ 完成。产物在工作区 data/runs_ros/；停止：docker compose --profile ros2 down"
