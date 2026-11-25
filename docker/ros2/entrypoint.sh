#!/usr/bin/env bash
# ROS2 场景容器入口：加载 ROS 环境（core profile 不依赖本镜像）
set -e
if [ -f /opt/ros/humble/setup.bash ]; then
  # shellcheck disable=SC1091
  source /opt/ros/humble/setup.bash
fi
export TURTLEBOT3_MODEL="${TURTLEBOT3_MODEL:-waffle}"
export GAZEBO_MODEL_PATH="/opt/ros/humble/share/turtlebot3_gazebo/models:${GAZEBO_MODEL_PATH:-}"
echo "[ros2-lab] ROS_DISTRO=${ROS_DISTRO:-humble} TURTLEBOT3_MODEL=${TURTLEBOT3_MODEL}"
exec "$@"
