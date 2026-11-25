# ROS2 场景镜像（T17）：Humble + Gazebo + TurtleBot3 + Nav2
# 构建（Linux）：docker build -f docker/ros2/Dockerfile -t robo-scientist-ros2:dev .
# 运行：docker compose --profile ros2 up
# 说明：本机为 Windows，未在此环境构建；TR-17.1 需在 Linux 主机/云主机执行。

FROM osrf/ros:humble-desktop-full

ENV DEBIAN_FRONTEND=noninteractive \
    TURTLEBOT3_MODEL=waffle \
    GAZEBO_HEADLESS=1 \
    PYTHONUNBUFFERED=1

# Nav2 + TurtleBot3 仿真包 + 常用工具
RUN apt-get update && apt-get install -y --no-install-recommends \
        ros-humble-navigation2 \
        ros-humble-nav2-bringup \
        ros-humble-turtlebot3 \
        ros-humble-turtlebot3-simulations \
        ros-humble-turtlebot3-navigation2 \
        python3-pip \
        python3-colcon-common-extensions \
        git \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖（A2A/MCP 客户端与统计）
RUN pip3 install --no-cache-dir \
        "pydantic>=2.7" "httpx>=0.27" "pyyaml>=6.0" "numpy>=1.24" \
        "pandas>=2.0" "matplotlib>=3.8" "scipy>=1.11"

WORKDIR /app
COPY src ./src
COPY scripts ./scripts
COPY docker/ros2/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

ENV PYTHONPATH=/app/src:/opt/ros/humble/lib/python3.10/site-packages
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["sleep", "infinity"]
