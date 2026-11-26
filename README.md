<div align="center">

# 晓悦 XiaoYue

**基于书生大模型开发的 AI 科研系统平台**

一支会自己提假设、真跑实验、彼此挑毛病并改正的 AI 科研小队

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![Model](https://img.shields.io/badge/LLM-%E4%B9%A6%E7%94%9FIntern--S2-orange)](https://internlm.intern-ai.org.cn/)
[![Protocol](https://img.shields.io/badge/protocol-MCP%20%C2%B7%20A2A-55c598)](docs/architecture.md)

</div>

---

> **商业使用提示**：本项目开源用于研究、教学与二次开发；如需商业化使用，须在此基础上做出不少于 **10%** 的实质性创新，详见[开源声明](#十开源声明与许可)。

## 一、它不是聊天机器人，是一支「AI 科研小队」

你给它一句自然语言研究问题，它不会只回你一段话，而是把问题拆成一支小队里的七份工作，
各自干活、互相挑毛病，然后改正，直到拿出可以被检验的结论。

| 角色 | 负责什么 |
|---|---|
| **首席科学家（PI）** | 拆解研究问题、确定成功标准、裁决分歧、统稿写报告 |
| **检索员** | 生成检索式，跨 OpenAlex / arXiv / Crossref / Semantic Scholar 搜文献，建立可引用的文献池；支持导入知网、EndNote、RefWorks、NoteExpress 导出的 RIS / BibTeX 题录 |
| **精读员** | 逐篇精读（含图表多模态理解），抽取结论、方法与可复用的证据 |
| **假设生成器** | 提出**可证伪**假设：零假设、自变量、因变量、控制变量、证伪条件 |
| **实验工程师** | 把假设变成实验方案（DSL），再变成**真正的程序**，在隔离环境里执行 |
| **统计师** | 对原始 run 数据做假设检验、效应量、稳健性分析，给出统计结论 |
| **审稿人** | 对抗式审稿：挑方案漏洞、挑统计滥用、挑结论越界，驳回并要求修订 |

关键在于「互相挑毛病」不是修辞：审稿人会**驳回**方案或报告（默认最多 2 轮修订），
统计师会拒绝在样本量不足时下结论，PI 会在证据不足时保守驳回而不是"顺着写下去"。

## 二、它真的会「做实验」，不是只写文字

- 实验方案以结构化 DSL 表达（环境 id、算法、臂、参数网格、种子、重复次数、预算、评价指标），
  通过校验后由流水线**生成并运行真实程序**。
- 执行发生在**隔离环境**里：Gymnasium / MiniGrid + stable-baselines3 的强化学习实验，
  或 ROS2 + Gazebo + Nav2 的机器人导航实验（场景 B）。
- 拿到的是**原始数据**：每个 run 的逐步日志、评价曲线、终端指标与产物文件。
- 数据进统计环节：Mann-Whitney U、效应量（Cohen's d）、多重比较校正、置信区间、样本量与功效核算。
- 结论只允许由数据支撑——数据不支持就写"不支持"，而不是编一个漂亮的故事。

## 三、「三可」是硬约束

| 三可 | 具体做法 |
|---|---|
| **可检验** | 假设必须带零假设与证伪条件；结论必须能被实验数据或论文证据检验，不能只靠语言自洽 |
| **可追溯** | 每条关键结论都挂 claim ↔ source 证据链：指向论文页码，或指向某个 run 的实验记录 |
| **可复现** | 一键导出**复现包**：实验 DSL、种子、代码、原始数据、统计脚本、报告与复现说明书 |

复现包的设计目标是极端保守：**别人不用 AI、不用任何 API Key**，按说明书就能重跑一遍并比对结果；
仓库内另带 `scripts/repro_check.py` 做环境与固定种子的偏差自检（阈值 ≤10%，不需要密钥）。

## 四、一眼看清它怎么跑

```
intake 立项 → search 检索 → read 精读 → hypothesize 假设 → plan 方案
        → approve 人工审批（Human-in-the-loop 中断）
        → execute 实验 → analyze 统计 → review 审稿 ⇄ write 写作
        → archive 归档（复现包）
```

- 编排基于 **LangGraph 状态机**，支持 checkpoint 断点续跑与中断恢复；`review` 与 `write` 之间是可迭代回路。
- 工作台（浏览器）把这条链路做成 8 个视图：总览/新建、研究看板、实时消息流、实验、文献与证据、报告、谱系图、用量与追踪。
- 人工审批是必经环节：方案规模（臂 × 种子 × 轮 = run 数、单 run 步数）在审批卡片上写清楚，你点「通过」它才真的开跑。

## 五、快速开始

### 方式 1：Windows 一键启动（推荐）

```text
双击  一键启动.bat          # 起服务并自动开浏览器 http://127.0.0.1:8000/
双击  一键启动-快速演示.bat  # 演示预算：每 run 600 步、2 个种子，几分钟出结果
双击  一键停止.bat          # 关服务
```

### 方式 2：手动安装

```bash
# 1. 环境（Python 3.11+；3.12 已验证）
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # Linux/macOS

# 2. 安装
pip install -e ".[dev,orchestrator,mcp,api,literature,rl]"

# 3. 配置书生 API Key（https://internlm.intern-ai.org.cn/ 注册获取）
copy .env.example .env          # 编辑并填入 INTERN_API_KEY

# 4. 网关冒烟
python scripts/smoke_models.py

# 5. 启动 API + 工作台
python -m robo_scientist.api.server     # 或 robo-api，端口用 ROBO_API_PORT 覆盖

# 6. 不消耗模型额度的演示数据（可选）
python scripts/seed_demo.py

# 7. 命令行跑一次完整七角色闭环（产物落 data/）
python scripts/try_agents_e2e.py --only 1 --timesteps 600 --seeds 0,1
```

### 方式 3：Docker

```bash
docker compose --profile core up        # 平台主流程
docker compose --profile ros2 up        # ROS2 深度场景（需 Linux + NVIDIA）
```

## 六、技术栈

| 层 | 选型 |
|---|---|
| 大模型 | 书生 `intern-s2`（科学推理/规划，thinking）· `internvl3.5`（图表与截图理解）· `intern-s1-pro`（联网检索）· `intern-s2-preview-35b`（轻量降本） |
| 编排 | LangGraph 状态机（checkpoint / HITL 中断 / 迭代回路） |
| 协议 | MCP（工具）· A2A（智能体间协作）· Agent Skills（`SKILL.md`） |
| 实验 | Gymnasium + MiniGrid + stable-baselines3 · ROS2 Humble + Gazebo + Nav2 |
| 平台 | FastAPI + SSE · 零构建静态工作台（原生 HTML/CSS/JS） |
| 记忆/证据 | SQLite 长记忆（项目/决策/文献/证据/假设/run）+ 可插拔向量检索 · claim↔source 证据链 |

## 七、仓库结构

```
src/robo_scientist/   后端主包（模型网关、编排、七角色智能体、记忆、证据、API、CLI）
src/mcp_servers/      MCP 工具服务器（literature / sandbox / rl_lab / stats_viz / ros_lab）
frontend/             静态工作台（原生 HTML/CSS/JS，FastAPI 托管，零构建）
skills/               Agent Skills 科研技能库（SKILL.md）
evals/                ResearchBench-Embodied 评测集与消融实验
docker/               沙箱与 ROS2 场景镜像
scripts/              冒烟、端到端、评测、复现自检、演示数据
tests/                自动化测试（230+ 用例）
docs/                 架构、技术报告、运行手册、外部试用包
```

## 八、验证与评测

```bash
.venv\Scripts\python.exe -m pytest -q          # 自动化测试
python scripts/repro_check.py --env-only       # 复现自检（不需要 API Key）
python scripts/run_eval.py --help              # 评测集跑批
```

- `evals/` 含 ResearchBench-Embodied 评测问题集、协作/假设/严谨性消融脚本与报告。
- 每条流水线阶段都有结构化事件（SSE），可在「实时消息流」与「用量与追踪」里逐步核对 token、耗时与缓存命中。

## 九、文档

- 架构与长记忆/证据链设计：[docs/architecture.md](docs/architecture.md)
- 技术报告：[docs/technical_report.md](docs/technical_report.md)
- Linux 复现手册（云主机 / ROS2 自检 / 并发压测）：[docs/linux_runbook.md](docs/linux_runbook.md)
- 外部试用包：[docs/trial/trial_pack.md](docs/trial/trial_pack.md)
- 需求规格与实现计划：[.trae/specs/robo-scientist/spec.md](.trae/specs/robo-scientist/spec.md)

## 十、开源声明与许可

### 开源声明（商业使用约定）

本项目代码以 Apache-2.0 协议开源（见 [LICENSE](LICENSE)），欢迎学习、研究、教学与二次开发。

在此基础上，项目方提出一条明确的商业使用约定：

> **如需将本项目（或其衍生版本）用于商业化，须在此基础上做出不少于 10% 的实质性创新。**

即必须在架构、算法、实验能力、评测方法或产品形态上形成可识别的自主贡献，而不仅是改名、换皮、调参或原样部署后收费。

| 场景 | 是否可直接使用 |
|---|---|
| 学术研究、教学、个人学习、开源二次开发 | 可以，注明出处即可 |
| 非营利机构内部使用 | 可以，注明出处即可 |
| 对外提供付费产品 / 商业服务 / 定制交付 | 需先取得项目方书面同意，并满足上述创新度要求 |

- 「10% 创新」的判定口径：以可审查的代码与设计变更记录、以及随附的说明文档为依据，双方书面确认为准。
- 商业合作、授权与技术支持的接洽方式，请在仓库 Issue 中说明用途，项目方会给出确认流程。
- 本约定是项目方对商业使用的善意要求与社区共识；若需具备法律效力的商业授权条款，双方另行签署授权协议。

### 其他声明

- 免责声明：本系统定位为科研辅助工具。生成的实验代码只在隔离沙箱中执行，研究结论须经研究者审核后方可用于正式用途。
- 本项目最初为第三届「兴智杯」全国人工智能创新应用大赛参赛作品（大模型智能体关键能力技术创新赛 · 方向 1 AI4S 科学智能体），现开源以方便复现与二次开发。
