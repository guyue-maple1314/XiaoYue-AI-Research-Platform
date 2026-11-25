# 知机 RoboScientist

> **基于书生大模型的具身智能/机器人学科自主科研智能体 —— 让 AI 成为机器人学家（The AI Roboticist）**
>
> 第三届「兴智杯」全国人工智能创新应用大赛 · 大模型智能体关键能力技术创新赛 · 方向 1（AI4S 科学智能体）参赛作品

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![Model](https://img.shields.io/badge/LLM-%E4%B9%A6%E7%94%9FIntern--S2-orange)](https://internlm.intern-ai.org.cn/)

## 这是什么

给定一个机器人学 / 具身智能 / 强化学习方向的自然语言研究问题，RoboScientist 会模拟一支数字化科研团队，自主完成覆盖「**搜、读、算、做、写**」的科研闭环：

```
研究问题 → 文献检索综述 → 多模态图表精读(InternVL) → 可证伪假设 → 对照实验方案
        → 仿真实验自动执行(Gymnasium/MiniGrid · ROS2/Gazebo) → 统计检验
        → 对抗式审稿 → 自诊断自修复与迭代 → 带证据链的技术报告
```

### 差异化定位

- **学科空白**：现有 AI Scientist 类系统面向通用 ML 论文生成；FAEA/RPG（2026）等具身智能工作是"让 Agent 当机器人控制器"。RoboScientist 首个以**机器人学家的科研方法论**为核心，让 AI **研究**机器人学。
- **与书生·端砚互补**：端砚覆盖生命/地球/物质等六大自然科学的湿实验与大科学装置闭环；本项目面向"人工科学（AI/机器人学）"，全开源、轻量化、协议开放。
- **双协议开放**：科学工具全部 **MCP** 化（任意外部 harness 可复用），智能体间通过 **A2A** 协作；核心编排基于 LangGraph，harness 无关。

### 技术栈

| 层 | 选型 |
|---|---|
| 大模型 | 书生 `intern-s2`（科学推理/规划，256K，thinking 模式）· `internvl3.5`（图表/截图理解）· `intern-s1-pro`（联网检索）· `intern-s2-preview-35b`（轻量降本） |
| 编排 | LangGraph 状态机（checkpoint / HITL 中断 / 迭代回路） |
| 协议 | MCP（工具）· A2A（智能体协作）· Agent Skills（`SKILL.md`） |
| 实验 | Gymnasium + MiniGrid + stable-baselines3（场景 A）· ROS2 Humble + Gazebo + Nav2（场景 B） |
| 平台 | FastAPI + SSE · 零构建静态工作台（原生 HTML/CSS/JS，FastAPI 托管） |
| 记忆/证据 | SQLite + 可插拔向量（默认确定性哈希，可选 Chroma） · 假设/实验谱系 · claim↔source 证据链 |

## 快速开始

> 项目处于参赛开发期，以下命令随里程碑逐步可用。

```bash
# 1. 准备环境（Python 3.11+；LangGraph 1.x async HITL 硬性要求，3.12 已验证）
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

# 2. 安装（按需要选择 extras）
pip install -e ".[dev,orchestrator]"

# 3. 配置书生 API Key
copy .env.example .env        # Windows
# cp .env.example .env        # Linux/macOS
# 编辑 .env 填入 INTERN_API_KEY（https://internlm.intern-ai.org.cn/ 注册获取）

# 4. 模型网关冒烟测试
python scripts/smoke_models.py

# 5. 启动 API + 研究工作台（浏览器打开 http://127.0.0.1:8000/）
python -m robo_scientist.api.server
#   或：robo-api        （端口可用 ROBO_API_PORT 覆盖）

# 6. 命令行跑一次真实端到端研究（七角色闭环，产物落 data/agent_runs 与 data/exports）
python scripts/try_agents_e2e.py --only 1 --timesteps 600 --seeds 0,1

# 7. 复现自检（环境 + 固定种子偏差 ≤10%，无需 API Key）
python scripts/repro_check.py --env-only
```

### 工作台演示数据（不消耗模型额度）

```bash
python scripts/seed_demo.py          # 写入一个已完成的研究项目到记忆库
python -m robo_scientist.api.server  # 打开 http://127.0.0.1:8000/ 即可查看七个视图
```

### Docker 一键启动（评测/交付形态）

```bash
docker compose --profile core up
# ROS2 深度场景（需 Linux + NVIDIA）
docker compose --profile ros2 up
```

## 仓库结构

```
src/robo_scientist/   后端主包（模型网关、编排、智能体、记忆、证据、API、CLI）
src/mcp_servers/      MCP 工具服务器（literature / sandbox / rl_lab / stats_viz / ros_lab）
frontend/             静态研究工作台（原生 HTML/CSS/JS，FastAPI 直接托管，零构建依赖）
skills/               Agent Skills 科研技能库（SKILL.md）
evals/                ResearchBench-Embodied 评测集与消融实验（报告在 evals/report/）
docker/               沙箱与 ROS2 场景镜像
docs/                 架构/演示报告/试用包/彩排问答/第三方许可
scripts/              冒烟、端到端、评测、复现自检、演示数据脚本
tests/                自动化测试（204+ 用例）
.trae/specs/          需求规格(spec.md)与实现计划(tasks.md)
```

## 文档

- 需求规格：[.trae/specs/robo-scientist/spec.md](.trae/specs/robo-scientist/spec.md)
- 实现计划与逐任务证据：[.trae/specs/robo-scientist/tasks.md](.trae/specs/robo-scientist/tasks.md)
- 架构文档：[docs/architecture.md](docs/architecture.md)（含长记忆与证据链设计）
- 彩排问答：[docs/rehearsal_qa.md](docs/rehearsal_qa.md)
- 答辩 PPT：[docs/defense.pptx](docs/defense.pptx)（18 页，`python scripts/make_pptx.py` 可重新生成）
- 演示视频：[docs/demo_video.mp4](docs/demo_video.mp4)（约 3 分钟，真实工作台截图；`python scripts/make_demo_video.py` 可重新生成）
- Linux 一键执行手册：[docs/linux_runbook.md](docs/linux_runbook.md)（云主机复现 / ROS2 自检 / 并发压测 / 试用流程）
- 外部试用包：[docs/trial/trial_pack.md](docs/trial/trial_pack.md) ｜ 离线问卷：[docs/trial/survey.html](docs/trial/survey.html)

## 免责声明

本系统定位为科研辅助工具，生成的实验代码仅在隔离沙箱中执行，研究结论须经研究者审核后方可用于正式用途。
