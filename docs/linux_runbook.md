# Linux 一键执行手册（T17 / T21）

> 本机为 Windows，无 Docker/ROS2，因此以下两项由**团队在 Linux 云主机**执行。
> 所有命令均在仓库根目录、干净 Ubuntu 22.04 上执行；本文件可整段复制。

## 0. 前置（一次性）

```bash
sudo apt-get update && sudo apt-get install -y curl git
# 安装 Docker（官方脚本）
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker
docker --version && docker compose version
```

仓库与配置：

```bash
git clone <仓库地址> robo-scientist && cd robo-scientist
cp .env.example .env
# 编辑 .env：INTERN_API_KEY=...（全链路需要；仅实验层可留空）
```

## 1. TR-21.1：core profile 一键复现（由非作者执行）

```bash
bash scripts/linux_core_repro.sh
```

预期输出：
- `✓ health 200`
- `[✓] Python 3.12.x` … 12 个依赖全部 ✓
- 两次固定种子跑，`最大相对偏差 ≤ 10%`（本机 Windows 实测 0.00%）
- 最后打印 `data/repro_check.json` 路径

把 `run.log`、`data/repro_check.json`、`curl /api/health` 输出贴进任务书 TR-21.1。

停止服务（避免端口占用）：

```bash
docker compose --profile core down
```

## 2. TR-17.1：ROS2 真机矩阵

### 2.1 先做容器自检（约 10 分钟）

```bash
bash scripts/linux_ros2_check.sh
```

预期：
- ROS_DISTRO=humble；`ros2`/`gz` 可执行；nav2/turtlebot3 包存在
- 容器内 simulated 矩阵 20 例跑通，产物 `data/runs_ros/EXP-nav-dwb-mppi/`
- 最后一行会提示 `robo_nav_bench` 是否存在

### 2.2 真实 Gazebo 矩阵（需要补一个 launch 包）

当前仓库**尚未包含** `robo_nav_bench`（真实矩阵的 Gazebo 场景与指标采集 launch）。
它的职责是：加载 TurtleBot3 world → 以给定规划器（DWB/MPPI）与障碍密度启动 Nav2 →
发送目标点 → 采集成功率/路径长度/碰撞/用时 → 输出 `NAV_METRIC key=value` 行。

实现后运行：

```bash
docker compose --profile ros2 run --rm ros2-lab bash -lc \
  'python3 scripts/try_ros_lab.py --backend ros2 --episodes 5 --out data/runs_ros'
```

**如实说明**：在 `robo_nav_bench` 落地并有真机产物之前，TR-17.1 仍记为未完成；
不要在答辩材料中把模拟结果当作 Gazebo 真机结论。

## 3. 并发压测（TR-2.2，等提额后复测）

```bash
docker compose exec -T api python scripts/concurrency_test.py --n 8 --burst 36
```

- 提额前基线（作者本机实测）：8 并发全成功（1.0s，p50 837ms）；36 突发全部排队成功，
  吞吐 78.8 rpm，**无 429**（令牌桶生效）。
- 提额通过后：把 `.env` 的 `INTERN_RATE_LIMIT_RPM` 调大，重启 api，再跑同一命令，
  对比 `throughput_rpm` 与 `p50/max` 延迟即可形成 TR-2.2 的前后对照。

## 4. 外部试用（T19，真人执行）

1. 把 `docs/trial/survey.html` 发给试用者（**单文件、离线可用**，浏览器直接打开）。
2. 组织者按 `docs/trial/trial_pack.md` 的 8 个任务卡引导（30–40 分钟）。
3. 试用者点「导出 JSON」，把 `<P01>.json` 发回。
4. 汇总：

```bash
python scripts/analyze_trial.py evals/trial/P01.json evals/trial/P02.json evals/trial/P03.json
```

产出 `evals/trial/summary.md`（SUS、任务完成率、价值评分、省时倍数、P0/P1/P2 问题分级）。

> 红线：不得伪造参与者数据；不足 3 份时如实记录「进行中」。
