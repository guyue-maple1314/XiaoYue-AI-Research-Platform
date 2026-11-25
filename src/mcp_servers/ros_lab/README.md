# ros_lab MCP / A2A Server（T17，场景 B）

ROS2 Humble + Gazebo + TurtleBot3 + Nav2 移动机器人导航实验。以独立 A2A 服务部署（Linux + NVIDIA）。

规划工具：

- `run_navigation_matrix` — world × 规划器(DWB/MPPI) × 障碍密度 × episodes × 种子
- `collect_metrics` — 成功率、路径长度、碰撞次数、用时
- `capture_view` — Gazebo/rviz2 截图（可选录像）

compose profile：`ros2`；开发机无 GPU 时使用云端 Linux 结果与预录产物。
