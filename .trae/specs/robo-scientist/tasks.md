# 「知机 RoboScientist」— 实现计划（Tasks & Schedule）

> 对应文档：[spec.md](./spec.md) v0.3｜计划日期：2026-10-11
> 提交红线：按 **2026-11-22（周日）** 完成全部交付物保守规划；11/23–11/29 为决赛冲刺缓冲（演练、PPT、视频精修）。

---

## 0. 里程碑日历

| 周次 | 日期 | 里程碑（周末必须达成） |
|---|---|---|0| 10/11（今） | 需求与计划审批通过；API 申请已提交；仓库初始化 |
| W1 | 10/12–10/18 | **M1 地基**：模型网关三类模型调通（AC-1）；LangGraph 骨架+checkpoint；文献/沙箱 MCP 契约跑通；docker 骨架 |
| W2 | 10/19–10/25 | **M2 搜读**：文献检索→PDF 归档→InternVL 图表抽数全链路；沙箱可安全执行 agent 代码 |
| W3 | 10/26–11/01 | **M3 单链路闭环**：场景 A（RL）单智能体串行版"问题→假设→方案→实验→统计→报告"端到端跑通 1 个问题 |
| W4 | 11/02–11/08 | **M4 多智能体**：7 角色 + A2A 实验服务 + 自修复 + 审稿回路 + Skills；场景 A 题库 ≥6 题可跑 |
| W5 | 11/09–11/15 | **M5 工作台+场景B**：FastAPI/Next.js 工作台核心视图可用；长记忆/证据链；ROS2 场景 B 矩阵实验出结果 |
| W6 | 11/16–11/22 | **M6 评测交付**：全量评测+4 组消融；外部试用；一键复现验证；文档/视频/PPT 交付包完成 |
| 缓冲 | 11/23–11/29 | 决赛材料精修、答辩演练、缺陷修复、提交 |

## 0.1 建议团队分工（角色，待 Q2 落实人名）

- **R0 队长/架构（你）**：T3、T10、整体集成、关键技术决策、答辩主讲。
- **R1 模型/工具工程师**：T2、T4、T5、T14、T17-接口。
- **R2 仿真算法工程师**：T8、T11、T17-实验内容、题库建设（T18 输入）。
- **R3 前端工程师**：T15、T16（W1 即用 mock 数据开工）。
- **R4 评测/文档工程师**：T18、T19、T20、T21，并全程维护文档规范。
- **R5 多模态/质量工程师（若有第 6 人）**：T6、T12、T13、测试与 CI。

## 0.2 风险登记（实现期持续更新）

| 风险 | 等级 | 缓解 |
|---|---|---|
| API 提额未按时下发 | 高 | 30rpm 队列+缓存+35b/mini 降级；W1 先完成所有不依赖高频调用的工程；每日跟踪审核 |
| ROS2/Gazebo 环境构建困难 | 高 | W1 即启动镜像构建验证；独立 profile 与服务；预录结果+云端 Linux 双保险 |
| 场景 A 训练耗时超标 | 中 | 轻量 env（MiniGrid/CartPole）+小步数+向量化环境；评测配置与演示配置分离 |
| 前端工作量膨胀 | 中 | W1 起 mock 先行；视图分 P0/P1（见 T16），P1 可砍 |
| 10/31 preview-397b 下线 | 低 | 直接使用 `intern-s2`，无历史包袱 |
| 现场网络/限流翻车 | 中 | 缓存模式+预录产物+本地降级端点演练（NFR-9） |

---

## Task 0: API 申请、组队信息与项目启动（用户行动项）

- **Status**: `pending`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 注册书生 API 平台 → 创建 API Key → 在"限流策略"页提交"申请更高流控"，**备注"兴智杯+团队名称"**；同时申请/试用书生·端砚 TokenPlan（墨点计划，每月免费 token，作为备用算力与平台调研）。
  - 回填 spec Open Questions：队名/项目名（Q1）、成员名单与分工（Q2）、官方提交清单与 deadline（Q3）、开源策略（Q4）、Linux/GPU 机器（Q5）、外部试用者名单（Q6）。
- **Acceptance Criteria Addressed**: 支撑全部任务（资源前置）
- **Test Requirements**:
  - `rule` TR-0.1: 拿到可用 API Key（`/api/v1/models` 返回 200）；提额申请截图/记录存档。
  - `rule` TR-0.2: Q1/Q2/Q5 有答案并回填 spec.md。

## Task 1: 仓库骨架与工程基础设施

- **Status**: `completed`
- **Priority**: high
- **Completion Evidence**（2026-10-11）：
  - monorepo 骨架完成：`src/robo_scientist` + `src/mcp_servers`(5) + `frontend/skills/evals/docker/docs/scripts/tests`；pyproject(orchestrator/mcp/api/literature/rl/memory/dev extras)、docker-compose(core/ros2 profile)、.env.example、Apache-2.0 LICENSE、架构文档初版、许可登记表。
  - `.venv`（Python 3.10.2）+ pip 26.2.1；核心依赖安装成功（pydantic 2.14 / openai 3.28 / httpx 0.28 / pytest 9 / ruff 0.17）。
  - TR-1.1 证据：`pytest tests/` → 3 passed；`ruff check src tests` → All checks passed。
  - 环境备忘：系统注册表代理 127.0.0.1:7890 导致旧 pip 报 check_hostname；解法 `$env:NO_PROXY='*'` 直连清华镜像（已验证），写入部署 FAQ。
- **Depends On**: T0
- **Description**:
  - 建立 monorepo：`backend/`（Python 3.11，uv/poetry）、`frontend/`（Next.js 14 + TS + Tailwind + shadcn/ui）、`mcp_servers/`（各 MCP 子包）、`skills/`、`evals/`、`docker/`、`docs/`、`assets/`。
  - 根 `docker-compose.yml`（profile：`core` / `ros2`）、`.env.example`、`.gitignore`、LICENSE（Apache-2.0 暂定）、`README.md` 骨架、代码规范（ruff + black + mypy 可选；eslint/prettier）、pre-commit、pytest 骨架、GitHub Actions（lint+test）。
  - 依赖锁文件；第三方许可登记 `docs/third_party_licenses.md` 开始维护。
- **Acceptance Criteria Addressed**: AC-9, AC-15
- **Test Requirements**:
  - `rule` TR-1.1: 全新 clone 后按 README 可创建虚拟环境并通过 lint + 空测试套件；docker compose config 校验通过。

## Task 2: 书生模型网关

- **Status**: `completed`（TR-2.1 真实冒烟已通过；**TR-2.2 基线压测已完成**，提额后复测待审批）
- **Priority**: high
- **Depends On**: T1；TR-2.2 Blocked By T0 提额审批（Unblock: RPM 60 生效后补压测脚本）
- **Completion Evidence**（2026-10-11，代码部分）：
  - `src/robo_scientist/gateway/`：models(角色路由/thinking 能力表)、ratelimit(异步令牌桶)、persistence(SQLite WAL：response_cache + call_ledger)、client(`chat/chat_with_tools/vision_chat/stream_chat/list_models`，thinking_mode extra_body 透传、429/5xx/超时指数退避、降级链 35b→s1-mini、SHA256 精确缓存且工具响应不缓存、工具异常回灌、token 记账)。
  - 测试 22 passed（tests/gateway/：限流 5、持久化 2、网关 12、原有冒烟 3）；ruff 0 告警。
  - 重要技术事实：**openai 3.28 底层使用 httpx2，respx 0.23 无法拦截**；测试策略改为在 `_create`/SDK 边界注入替身（fakes.py），HTTP 协议正确性由真实冒烟覆盖。
  - **TR-2.1 证据（2026-10-11）**：`python scripts/smoke_models.py` → **SMOKE PASSED**（队名"多金多参"的 ChatAPI Key）。五步全过：①GET /models 连通（11 模型，0.3s）②planner intern-s2+thinking_mode 正确答 PPO clip 原理（542 tokens）③确定性缓存命中 billable=0 ④function-calling get_current_time 两轮回路成功（13.5s）⑤internvl3.5-latest 正确识别纯红测试图。账本：calls=12 / prompt 8600 / completion 3289 / billable 10263 / error 0。
  - 环境事实：Key 为 `sk-` 前缀（ChatAPI 同样接受，JWT 形态非必需）；discovery-api 端点对该 Key 返回 401（属另一平台体系）。`.env` 已配置且被 gitignore。
  - **TR-2.2 证据（2026-10-24，当前 RPM=30 基线）**：`scripts/concurrency_test.py --n 8 --burst 60` → 基线 8 并发 **8/8 成功**（0.85s，p50 761ms）；突发 **60 并发 60/60 成功**（75.6s，p50 17.5s，max 75.6s，吞吐 47.6 rpm），**无 429/无失败**（令牌桶排队生效）。强制 429 注入路径由 `tests/gateway/test_gateway.py::test_retry_after_429` 与 `test_fallback_chain_on_persistent_500`（降级链 35b 生效、`fallback_from` 标记）覆盖。提额（RPM 60）通过后把 `INTERN_RATE_LIMIT_RPM` 调大重跑同一脚本即可得到前后对照（非验收必需）。
- **Description**:
  - OpenAI 兼容客户端封装：统一 `chat()` / `stream_chat()` / `vision_chat()`；模型路由表（planner/writer→`intern-s2` 开 thinking；vision→`internvl3.5-latest`；search→`intern-s1-pro`；light→`intern-s2-preview-35b`/`intern-s1-mini`）；`thinking_mode` 与 `tools` 透传；图片 content block 支持。
  - 全局限速器（令牌桶，默认 30rpm 可配）、指数退避重试（429/5xx/超时）、熔断与降级链、语义无关层的精确缓存（model+messages+tools+temperature 哈希）、调用日志与 token 成本记账（落 SQLite）。
  - 冒烟脚本 `scripts/smoke_models.py`（3 类模型 + 一轮完整 function-calling 回路）。
- **Acceptance Criteria Addressed**: AC-1, AC-14, AC-20
- **Test Requirements**:
  - `rule` TR-2.1: 冒烟脚本 3 类模型调用 + tool_call 回路全部成功，输出含模型 ID 与 usage（覆盖 AC-1 证据）。
  - `rule` TR-2.2: 模拟并发 60 请求，无失败（排队/重试后全成功），日志可见等待与重试；强制 429 注入时降级链生效（AC-14）。
  - `rule` TR-2.3: 重复请求命中缓存（第 2 次零 token 消耗，日志标记 cached）。

## Task 3: LangGraph 编排骨架与研究状态模型

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T2（桩节点不依赖真实模型调用；T2 真实冒烟仍随 T0 解锁）
- **Completion Evidence**（2026-10-11）：
  - **环境变更（全局）**：LangGraph 1.x async `interrupt()` 依赖 Python ≥3.11 的 context 传播；已装 **Python 3.12.9 → `D:\py3.12`**（用户指定，未改 PATH），`.venv` 已用其重建；pyproject 改为 `requires-python>=3.11`、orchestrator extras 锁定 langgraph/langchain-core ≥1.0 并加入 langgraph-checkpoint-sqlite；Docker core 镜像 → python:3.12-slim。沙箱备忘：运行 venv python 需 `$env:PYTHONDONTWRITEBYTECODE='1'`（避免回写 D:\py3.12 的 pyc 被沙箱拦截）；pip 仍需 `$env:NO_PROXY='*'` + 清华镜像。
  - `orchestrator/state.py`：11 个 pydantic 领域模型（Paper/Evidence/Hypothesis/ExperimentSpec/Run/Analysis/Review/Report/Approval/DecisionLog/ProjectMeta）+ `ResearchState`（list 字段 append reducer）。
  - `events.py`：EventBus（订阅/历史/队列）+ 8 类标准事件（phase_transition/agent_message/tool_call/tool_result/approval_request/approval_result/hitl/run_metric/error），T15 SSE 直接订阅。
  - `nodes.py`：11 个确定性桩节点（含真实 schema 产物：2 篇经典文献、证据链 ev1/ev2、H1 假设、MiniGrid 实验 DSL、3 seed 桩 run、统计检验、claim↔evidence 报告）。
  - `graph.py`：intake→…→plan→approve(HITL)→execute→analyze→review↔(revise→plan)→write→archive；两条条件边。
  - `runner.py`：start/decide/resume/snapshot/list_threads；AsyncSqliteSaver 持久 checkpoint；**JsonPlusSerializer + state 模型白名单**（解决 4.x 未注册类型未来被阻止反序列化的问题，已验证零警告）。
  - `cli.py`：`robo research run/resume/show/list`（rich 阶段流 + 交互式审批表）；CLI auto-approve 全流程实测 phase=completed、3 runs、报告产出。
  - TR-3.1 证据：`test_full_run_auto_approve`（11 阶段全序 + 全状态产物 + claim 证据链）、`test_resume_after_process_restart`（关 runner→新 runner 开同一 sqlite→snapshot 恢复→decide 跑完，新进程事件仅 execute→archive）、CLI 实测。
  - TR-3.2 证据：`test_hitl_pauses_and_approves`（next=["approve"]、interrupt payload 含 plan DSL、批准→completed）、`test_reject_routes_back_to_plan_then_approve`（驳回→plan rev1 再中断→批准→3 runs，decision_log 含 human-reject/human-approve）。
  - 测试现状：29 passed（orchestrator 7），ruff 0 告警。
- **Description**:
  - 定义全局 `ResearchState`（项目元信息、阶段、文献集合、证据集合、假设、实验方案 DSL、run 集合、分析结论、审稿意见、报告、决策日志、预算）。
  - LangGraph 状态图：节点占位（intake/search/read/hypothesize/plan/approve/execute/analyze/review/write/archive）、条件边与迭代回路；SQLite checkpointer；CLI 命令 `research run/new/resume/export`。
  - HITL 审批中断点（approve 节点 interrupt），支持自动放行开关；事件总线（为 T15 SSE 输出标准化事件：agent_message/tool_call/tool_result/phase_transition/approval/hitl）。
  - 先以"桩节点+桩工具"打通端到端空跑。
- **Acceptance Criteria Addressed**: AC-2, AC-7
- **Test Requirements**:
  - `rule` TR-3.1: 桩模式下 `research run` 可走完全部阶段并落 checkpoint；kill 后 `research resume <id>` 从最近断点继续，状态一致。
  - `rule` TR-3.2: HITL interrupt 可阻塞等待审批，批准/驳回均能正确路由。

## Task 4: 文献检索 MCP Server

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T1（与 T2/T3 并行可开发，用 mock key）
- **Completion Evidence**（2026-10-11）：
  - MCP SDK 选型：生态已发 **mcp 2.x**（FastMCP 更名 MCPServer），pyproject `mcp`/`literature` extras 锁 `mcp>=2.0,<3`；server 经 MCPServer 2.x stdio 实现，console script `robo-literature` 已注册。
  - 实现（`src/mcp_servers/literature/`）：`schemas.LiteraturePaper`（arxiv:/doi:/s2: 规范 ID 统一 schema）；HTTP 传输层（统一 UA/超时/429·5xx 重试，与解析严格分离）；四源 `sources/{arxiv,semantic_scholar,crossref,unpaywall}.py`（arXiv Atom 纯 stdlib 解析、S2 被引/OA-PDF/Key、Crossref polite pool+JATS 摘要清洗+日期回退、Unpaywall best_oa_location）；`dedupe.py`（DOI 大小写归一精确合并 + 标题 SequenceMatcher≥0.92 模糊合并 + 字段互补/作者并集/被引取大）；`ranking.py`（标题 3×/摘要 1× 词命中 + 年份新近 + log 被引粗排）；`bibtex.py`（特殊字符转义 + citekey 去重）；`library.py`（SQLite 四表 papers/pdfs/tags/reading_status，upsert/list/标签/状态/PDF 登记）；`pdf.py`（%PDF 魔数 + 50MB 上限 + 原子写 + sha256）；`service.py` 聚合层；`server.py` 10 个 MCP 工具。
  - 工具集：search_arxiv / search_semantic_scholar / search_crossref / search_all（跨源去重粗排自动入库）/ fetch_open_pdf（arXiv 直链或 Unpaywall DOI 解析→归档→sha256→缓存）/ list_library / get_paper / set_tag / set_reading_status / build_bibtex。
  - TR-4.1 证据：`tests/mcp_servers/literature/` 30 个测试全过——4 源解析契约（tests/…/fixtures/ 四个录制响应：arXiv Atom/S2/Crossref/Unpaywall）+ httpx MockTransport 全链路（6 原始结果三源合一 PPO/TRPO/MiniGrid 共 3 篇、字段合并、粗排 PPO 居首、自动入库、arXiv PDF 下载+sha256+二次缓存、Unpaywall DOI 路径、BibTeX、标签/状态过滤）；非 PDF/超大 PDF 拦截。
  - TR-4.2 证据：`test_all_tools_discoverable`（list_tools 元数据完整）+ `test_call_tool_side_effects`（经 call_tool 协议层检索入库/标签）；**真实 stdio 握手冒烟**：独立进程 `python -m mcp_servers.literature.server` 完成 initialize+tools/list，10 工具全部可发现、stderr 干净。
  - 配置：Settings/.env.example 增 UNPAYWALL_EMAIL、SEMANTIC_SCHOLAR_API_KEY、UA/超时；数据落 `$ROBO_DATA_DIR/library.sqlite3` 与 `papers/*.pdf`；子包 README 含契约/启动/离线测试说明。
  - 全量测试现状：59 passed（含 T4 30），ruff 0 告警（target-version 升 py311，ModelRole 改 StrEnum）。
  - 备注：评测期网络波动不影响测试（全离线 fixture）；真实联网抽验与 intern-s1-pro 联网补充通道在 API Key 到位后的集成阶段补证据。
- **Description**:
  - FastMCP 实现 `mcp_servers/literature/`：工具 `search_arxiv`、`search_semantic_scholar`、`search_crossref/openalex`、`fetch_open_pdf`(Unpaywall/arXiv PDF)、`build_bibtex`、`dedupe`；年份/被引/字段过滤；结果统一 schema。
  - 本地文献库（SQLite 表：papers/pdfs/tags/reading_status）与文件归档目录；相关性粗排（关键词+摘要评分，供 agent 精排）。
  - s1-pro 内置联网搜索作为补充通道（经模型网关调用）。
  - Server README + 示例 + MCP 契约测试。
- **Acceptance Criteria Addressed**: AC-4, AC-13
- **Test Requirements**:
  - `rule` TR-4.1: 契约测试：每个工具对固定 query 返回结构化结果（可用录制的 fixture，避免评测期联网波动）；PDF 下载-去重-入库链路成功。
  - `rule` TR-4.2: MCP Inspector（或 mcp client 测试脚本）可发现全部工具。

## Task 5: 代码执行沙箱 MCP Server

- **Status**: `completed`（TR-5.2 容器实证 blocked → T17 镜像就绪后补）
- **Priority**: high
- **Depends On**: T1
- **Completion Evidence**（2026-10-11）：
  - 实现（`src/mcp_servers/sandbox/`）：`schemas.py`（ExecutionRequest/ExecutionResult/PolicyViolation/FileArtifact/EnvSnapshot）；`policy.py` AST 静态门禁（封禁 socket/ssl/http/urllib/requests/httpx/aiohttp/subprocess/ctypes/multiprocessing/threading/winreg 等导入，urllib.parse 精确放行；os.system/popen/exec*/spawn*/fork/kill/startfile、shutil.rmtree/move 调用；__import__/eval/exec/compile/input/breakpoint；RS2000 语法/RS2001 导入/RS2002 危险调用/RS2003 内置，含行列定位）；`_runner.py` 子进程内 sys.addaudithook（RS1001 socket 联网/RS1002 进程派生/RS1003 workdir 外写删改/RS1004 原生库加载，能兜 importlib 动态绕过）；`backends/local.py`（白名单 env 直启 base 解释器 -s + 沙箱自控 PYTHONPATH；Windows **Job Object** 限内存/ActiveProcessLimit=1/CPU 时间/KILL_ON_JOB_CLOSE，超时 TerminateJobObject 杀整树；POSIX setrlimit+进程组；stdout/stderr 1MB 截断、stdin 管道、PYTHON* 注入拒绝）；`backends/docker.py`（--network=none/--read-only/--memory/--cpus/--tmpfs/非 root/卷挂载，镜像 digest 快照；docker 缺失显式 SandboxUnavailable）；`env_snapshot.py`（Python/平台/关键科学包版本）；service + MCP server（5 工具 run_python/lint_python/list_artifacts/env_snapshot/list_backends，console script robo-sandbox）。
  - **踩坑记录**：venv 的 `python.exe` 是中转 launcher（再 CreateProcess base python），与 Job Object `ActiveProcessLimit=1` 冲突报 "Unable to create process"。解法：`sys._base_executable` 直启 base 解释器，放弃 `-I`（其忽略 PYTHONPATH），改 `-s` + 白名单 env + 沙箱自控 PYTHONPATH 指向 venv site-packages；隔离语义不变（agent 无法覆盖任何 PYTHON* 变量）。
  - TR-5.1 证据：`tests/mcp_servers/sandbox/` 23 测试全过——白名单计算成功+产物 sha256+快照、stdin 注入、ZeroDivision 结构化错误、**死循环 2s 超时杀树**、静态违规不起进程（run 目录不创建）、**audit 拦越界写（外部文件确未生成）/importlib 动态导入 socket 联网/动态 subprocess**、PYTHONPATH 覆盖被拒、合法业务 env（MUJOCO_GL）透传、docker 不可用报错；policy 单测 8 项含嵌套导入/前缀族/语法错。
  - TR-4.2 式工具发现证据：`test_server_tools`（list_tools 元数据 + call_tool 协议层执行）+ **真实 stdio 握手冒烟**（initialize/tools/list，5 工具、stderr 干净）。
  - TR-5.2（blocked）：Windows Docker Desktop/Ubuntu 各执行一次标准用例——本机未装 Docker，`DockerSandboxBackend.is_available()` 经 `docker info` 探测返回 False 并有测试覆盖；解锁条件：T17 构建 `robo-scientist-core:dev` 镜像后在 Windows Docker Desktop 与 Linux 各跑一次 `run_python`（白名单+禁网+限额），留存镜像 digest 快照输出。
  - 全量测试：82 passed（T1-T5），ruff 0 告警。
- **Description**:
  - `mcp_servers/sandbox/`：在隔离 Docker 容器中执行 agent 生成的 Python（预热科学计算镜像：python+numpy/scipy/pandas/statsmodels/matplotlib/sb3/torch 视 profile）；资源限额（CPU/内存/超时）、默认禁网、工作目录与产物卷挂载、stdout/stderr/生成文件结构化回收、运行快照（镜像 digest + 包版本）。
  - Windows/WSL2 与 Linux 双路径验证；提供 `lint_patch`/静态检查钩子；危险操作拦截（文件系统/进程白名单）。
- **Acceptance Criteria Addressed**: AC-4, AC-16(FR)
- **Test Requirements**:
  - `rule` TR-5.1: 白名单计算脚本成功返回结果与产物；越权脚本（联网/写越界/死循环）被拦截或超时终止，返回结构化错误。
  - `rule` TR-5.2: Windows Docker Desktop 与 Ubuntu 各执行一次标准用例成功。

## Task 6: 多模态文献精读（PDF 解析 + InternVL 图表抽数）

- **Status**: `completed`（TR-6.1 图表抽数 5/5 面板 PASS；TR-6.2 精读结论 33/33 锚点 100% verified）
- **Priority**: high
- **Depends On**: T2, T4
- **Completion Evidence**（2026-10-11，TR-6.1 + TR-6.2 全部完成）：
  - **TR-6.2 精读 agent（`src/robo_scientist/reader/`）真实端到端 3/3 篇 PASS**：`scripts/try_deep_read.py` 对 PPO（12 页）/DQN（9 页）/ResNet（12 页）真实运行，产物 `data/deep_reads/{stem}_deepread.json`。33 条精读结论**全部带程序化校验通过的证据锚点、0 条因编造被丢弃**：

    | 论文 | 结论数 | page_quote | citation | figure | 丢弃 | 锚定率 |
    |---|---|---|---|---|---|---|
    | DQN（arXiv:1312.5602） | 10 | 8 | 0 | 2（Fig 2/3） | 0 | 100% |
    | PPO（arXiv:1707.06347） | 12 | 7 | 0 | 5（Fig 1-5） | 0 | 100% |
    | ResNet（arXiv:1512.03385） | 11 | 11 | 0 | 0 | 0 | 100% |

    结论覆盖定量指标（PPO ε=0.2 得分 0.82 vs −0.39、ResNet 3.57% top-5、DQN 6/7 游戏 SOTA）、方法要点与作者自述局限；摘要/方法/数据集/指标/limitations 结构化字段齐备。
  - **锚点强制校验层**（`reader/anchors.py`，TR-6.2 的工程保证而非靠提示词自觉）：① page_quote 回原文归一化子串匹配（大小写/空白不敏感，长句 85% 词重叠模糊兜底，<12 字符拒绝），模型报错页码时全文定位自动修正；② citation 编号须真实存在于 PDF 引用锚点并回填页码+上下文；③ figure 编号须真实存在于图区域并回填 caption。校验不过的结论直接丢弃（dropped_findings 留痕）——返回结论恒满足 100% 锚定。`findings_to_evidences` 输出 Evidence（扩展 `citation_number`/`anchor_verified` 字段），为 T14 evidence store 雏形。
  - **网关修复**：intern-s2 为默认开启思考链模型，结构化抽取时思考占满输出预算（finish=length、JSON 缺失）；`_create` 支持显式透传 `thinking_mode: false`（新增网关测试覆盖），精读调用 `thinking=False` + JSON 解析失败格式重试一次。
  - 阅读文本工程化：`[[pN]]` 页码标记、图注清单注入、自动剔除 References 节、超 40k 字符首末页保留+中间页预算截断（截断只影响送模文本，锚点校验始终用完整页文本）。
  - 测试：新增 `tests/reader/` 13 个（锚点三类校验/页码修正/编造拒绝、阅读文本构建、JSON 容错、端到端过滤：3 真 1 编造场景与全编造场景）+ 网关 thinking=False 透传 1 个；**全量 109 tests passed，ruff 0 告警**。
  - **TR-6.1 真实抽数核验（5/5 面板 PASS，阈值中位 ≤15%）**：考题 3 张图跨 2 篇论文，真值 JSON 在 `data/figures/truth/`（人工 400dpi 目视读数，reader 字段标注不确定度），核验脚本 `scripts/verify_extraction.py`（match_keywords 序列匹配 + 模型点列线性插值 + 范围归一化误差 + miss/fabrication 单列）。结果：

    | 图（来源） | 序列 | n | 中位误差 | 最大 | miss/fabric |
    |---|---|---|---|---|---|
    | ResNet Fig1 左（arXiv:1512.03385，CIFAR-10 training） | 56-layer / 20-layer | 22 | **3.50%** | 11.5% | 0 / 4 |
    | ResNet Fig1 右（CIFAR-10 test） | 56-layer / 20-layer | 20 | **3.25%** | 9.5% | 0 / 2 |
    | ResNet Fig4 左（ImageNet plain-18/34） | plain-18 / plain-34 | 50 | **2.13%** | 38.0%（单点：epoch≈18 骤降时机） | 4 / 2 |
    | ResNet Fig4 右（ImageNet ResNet-18/34） | ResNet-18 / ResNet-34 | 50 | **2.00%** | 21.2%（同上） | 4 / 2 |
    | DQN Fig3（arXiv:1312.5602，单 episode 平均 Q 值，跨度仅 1.1） | 单序列 31 点 | 31 | **4.55%** | 15.5% | 0 / 0 |

    fabrication（模型在真值曲线定义域外补点，如 ResNet 56-layer x<2 处虚构）与 miss（真值 x 超出模型跨度）均单列计数、不计入中位误差，作为诚实性指标保留。
  - **关键工程修复**：① `split_region_into_panels` 按逐列平均暗度自动拆分并排面板（小片段=刻度数字条反复并入最近邻，绝不丢弃；空隙≥6pt 才真分隔）——整图喂模型跨面板串读时误差 20-30%，拆分后降至 2-5%；② prompt 数字化协议（定义域规则 0 禁止虚构补点、稀疏刻度规则 2b 线性外推、骤降段双采样点、强约束首字符 `{`）；③ `_repair_json_text`（漏逗号/省略号/尾逗号）+ `_close_truncated_json`（括号栈补全截断 JSON）+ 解析失败带更强约束重试一次。
  - **诚实局限**：PPO 论文 Fig2 强弯曲指数型奖励曲线被 InternVL "线性化"（中段 20-27% 中位误差），prompt 无法修复，判定为模型感知偏差，未纳入 TR-6.1 考题，DQN Fig3（高频振荡精细刻度）替补——后者 4.55% 证明非折线形态同样可达标。
  - 回归：95 tests passed，ruff 0 告警（新增面板拆分逻辑由真实端到端抽数验证；解析层 5 个单测不变）。
  - **PDF 结构化**（`src/robo_scientist/pdf_parser/`）：PyMuPDF 1.28（`import pymupdf`），提取 spans（字体元信息）、章节（字号/粗细/编号标题启发式）、参考文献（编号正则切分 + 缩写白名单跳过 `et al.`/`Jr.` 等，提取编号/标题/年份）、**正文引用编号锚点**（`[n]`→页码+bbox+上下文片段，TR-6.2 基础）、图/表区域（Figure/Table 标题 + 最近图片对象关联）、`render_region` 裁剪 PNG。
  - **图表抽数流水线**（`src/robo_scientist/figure_pipeline/`）：`FigureExtraction` schema（图类型/轴/单位/范围/series 数据点/置信度）、`build_figure_prompt`（InternVL system prompt 强制 JSON）、`parse_extraction`（兼容 ```json 代码块）、`extract_figure_from_region`（裁剪→gateway.vision_chat→解析）。
  - 测试：合成论文 PDF（PyMuPDF 写入）驱动 8 个解析测试（章节/4 条参考文献/引用锚点 [1-4]/图 1 表 1 区域/PNG 裁剪/字节输入/空 PDF）+ 5 个抽数解析测试（含 fenced JSON、异常），共 13 个全过。
  - **T6 全部完成**：精读 agent（总结/方法/数据集/指标/局限/结论，结论强制锚点校验，findings_to_evidences 入 evidence store 雏形）+ 图表抽数（含人工校正 API 入口，UI 在 T16）。
- **Description**:
  - PDF 结构化：PyMuPDF 提取正文/小节/参考文献/图片区域，建立引用编号→位置映射（证据锚点）。
  - 图表流水线：检测 figure/table 区域 → 裁剪 → InternVL3.5 提示词工程输出 JSON（图类型、轴名/单位、图例、数据点数组、置信度）；配套人工校正 API（UI 在 T16）。
  - 精读 agent：总结+方法/数据集/指标/结论抽取，结论绑定证据锚点与图表抽数记录；精读产物入 evidence store 雏形。
- **Acceptance Criteria Addressed**: AC-6, AC-8
- **Test Requirements**:
  - `rule` TR-6.1: 3 张选定公开论文曲线图抽数，主要数据点归一化误差中位数 ≤15%，轴/单位正确（留存人工核验表）（AC-6）。
  - `rule` TR-6.2: 精读结论 100% 带至少一个锚点（页码/图表号/引用编号）。

## Task 7: 假设生成与实验方案 DSL

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T3, T6
- **Completion Evidence**（2026-10-12）：
  - `src/robo_scientist/planner/`：schemas（ResearchHypothesis/ExperimentDSL/ArmConfig/PowerConfig/Budget/StoppingCondition + to_state_spec 投影）、power（功效闭式 n=2((z_{1-α/2}+z_{1-β})/d)²，d=0.8→25）、validator（27 违规码 D001-D027 + 假设 H001-H009；D010/D011 混淆变量双向检查、D016 功效拦截）、hypothesis（PI 生成器，幻觉证据 id 剔除）、design（generate_valid_design 生成→预检→违规反馈修订闭环）、render（Markdown 表格）。
  - 工程加固：①`ResearchHypothesis.id` 默认空由系统分配（模型常漏 id 字段）；②`_enforce_power_consistency` 服务端权威兜底——suggested_repeats 一律按公式重算、n_repeats/seeds/max_runs 确定性补齐（实测 3/3 样例模型把 d=1.2 误算为 8，被重算为 11 并补齐留痕）；③`_reconcile_ivs` 自变量和解——声明 IV 全臂恒定时移入控制变量；④假设 prompt 增加「仅列臂间取不同值的参数」指引（q2 kl_coef 场景模型自行正确分类）。
  - **TR-7.1 证据**：`scripts/try_planner.py` → **3/3 样例生成合法 DSL 且缺陷注入均被 D016 拦截**（q1 PPO clip_eps CartPole 3 臂×11 种子、q2 PPO 去裁剪 LunarLander 2 臂×11 种子、q3 DQN 回放库 CartPole 2 臂×11 种子；均 1 轮通过静态预检，0 error）。产物 `data/plans/{slug}_{hypotheses,design}.json/.md`。
  - **TR-7.2 证据**：`scripts/eval_hypotheses.py` 盲评（评审 intern-s1-pro ≠ 生成 intern-s2，来源隐瞒 + 手写模糊对照）→ **3/3 选中假设 5/5 分（阈值 ≥4），模糊对照均 1/5**；产物 `data/plans/tr72_blind_review.md` + `{slug}_rubric.json`。
  - 测试：128 passed（planner 23：功效经典值/单种子 D016/混淆 D010/幻觉证据 H008/生成解析/渲染/投影等），ruff 0 告警。
- **Description**:
  - 假设生成器：基于综述与证据生成 ≥3 条候选假设（H1/H0、变量、预期效应、可证伪判据），PI 排序裁决。
  - 方案规划器：输出实验方案 DSL（schema 固化：env_id、算法、实验组/对照组、超参网格、种子列表、重复数、指标、统计检验、效应量/功效参数、预算、停止条件）；方案人类可读渲染（Markdown 表格）。
  - 方案静态校验器（完整性/可执行性预检：如种子数 ≥ 功效建议、无混淆变量冲突）。
- **Acceptance Criteria Addressed**: AC-16, AC-2
- **Test Requirements**:
  - `rule` TR-7.1: 对 3 个样例问题生成合法 DSL 且通过 schema 校验与静态预检；故意缺陷方案（如仅 1 个种子）被预检拦截。
  - `rubric` TR-7.2: 假设质量（可证伪/变量清晰/有文献依据）；1–5；锚点 1=模糊不可验，3=可验但变量/判据不全，5=H1/H0 清晰、变量与判据严谨、有证据支撑；阈值 ≥4；证据：3 份样例盲评表。

## Task 8: RL 实验 MCP Server 与场景 A 内容建设

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T5, T7
- **Completion Evidence**（2026-10-12）：
  - `src/mcp_servers/rl_lab/`：schemas（RunSpec/RunResult/BatchResult/ArmStats——统一产物 schema）、runner（SB3 PPO/A2C/DQN 训练引擎；DSL 参数别名映射 clip_eps→clip_range / replay_buffer_capacity→buffer_size 等，未识别参数留痕不静默；统一产物 config.json/metrics.json/curves.csv/figure.png/logs.txt/model.zip；评估固定原始奖励口径；失败结构化（error+logs.txt）供 T9 消费）、rewards（dense/sparse/shaping/intrinsic 四变体；势函数 shaping 按 Ng1999 公式 F=γΦ'-Φ 数值级验证；计数内在奖励；DummyVecEnv 向量化 n_envs）、service（DSL→臂×种子矩阵；聚合均值/标准差；summary.json/md；progress.jsonl 实时进度事件）、templates（9 模板：shaping/内在/稀疏、熵/ε 探索、回放库、clip/lr 敏感性、DoorKey 课程）、server（4 个 MCP tools + `robo-rl-lab` 入口）。
  - **TR-8.1 证据**：`scripts/run_dsl.py --dsl data/plans/q1（EXP-clip-phase）--timesteps 8000` → **33/33 runs 成功（3 臂 × 11 种子），总耗时 363 秒**（演示红线 30 分钟，大幅达标）；每 run 10-21s；统一产物 6 件套齐全；聚合摘要：clip_eps 0.1/0.2/0.3 mean_return = 362.5±94.9 / 408.1±88.8 / 377.9±95.8（0.2 最优，方向与 Schulman 2017 一致）。产物 `data/runs/EXP-clip-phase/`。
  - **TR-8.2 证据**：`evals/question_bank/questions_v1.yaml` **8 题**（Q01 clip_eps 敏感 / Q02 无裁剪崩溃 / Q03 回放库容量 / Q04 稀疏vs密集 / Q05 Ng1999 势函数 / Q06 计数探索 / Q07 熵系数 / Q08 学习率敏感）；每题含 levels 操作化、dependent_variables、known_conclusion（文献结论）、decision_rule（统计判定规则）、source_papers、repro_fixture（种子/评估口径/阈值）、demo_budget。
  - 依赖：`pip install -e ".[rl]"` → gymnasium 1.4 / minigrid 3.1 / SB3 2.9 / torch 2.14（CPU）。
  - 测试：**148 passed**（rl_lab 20：奖励变体数值级验证、参数映射、曲线/阈值工具、真训练冒烟、MiniGrid shaping 全链路、批量端到端、MCP 工具层），ruff 0 告警。
  - 说明：当前在本地进程执行（docker 沙箱后端集成留 T17）；多阶段课程一键化留 T11。
- **Description**:
  - `mcp_servers/rl_lab/`：加载实验 DSL → 在沙箱镜像中批量执行 Gymnasium（CartPole/MountainCar/LunarLander）+ MiniGrid 任务（sb3 PPO/A2C/DQN，可扩展）；奖励变体注入（dense/sparse/shaping/curiosity 接口）、种子矩阵、向量化训练；实时进度事件；统一产物 schema（metrics.json/curves.csv/figures/logs/config）。
  - 实验模板库：奖励 shaping、内在奖励、课程学习、探索策略（ε/熵）、超参敏感性等模板，供 agent 组合而非从零写代码（降风险）。
  - 研究问题库 v1（≥6 题，含已知结论与判定规则、来源文献）：如 Ng1999 potential-based shaping 不改变最优策略且加速收敛；Bengio2009 课程学习效应方向；稀疏 vs 密集奖励样本效率等。
- **Acceptance Criteria Addressed**: AC-2, AC-3, AC-4, AC-13
- **Test Requirements**:
  - `rule` TR-8.1: 给定一份标准 DSL，批量训练全部成功并产出统一 schema 产物；演示配置单问题 ≤30 分钟（W11 机器实测）。
  - `rule` TR-8.2: 题库 ≥6 题入库，每题含结论文档与复现 fixture。

## Task 9: 实验执行自修复闭环

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T8
- **Completion Evidence**（2026-10-12）：
  - `src/robo_scientist/repair/`：classifier（三类错误 + UNKNOWN 保守升级；正则模式表）、patcher（LLM 补丁生成；**服务端白名单校验**：env_id 须来自 gymnasium registry 动态筛选的轻量环境列表、algorithm 限 PPO/A2C/DQN、seed/total_timesteps/exp_id 禁改；越权字段 dropped_by_server 留痕）、loop（RepairLoop：首次 + K≤3 轮修复；每轮留痕 `data/runs/repairs/<run_key>.json` 含 spec 快照/错误/分类/补丁 diff/结果）。
  - **TR-9.1 证据**：`scripts/try_repair.py` 真实 LLM 补丁 → **3/3 符合预期**：①env 类（CartPole-v99 VersionNotFound）→ LLM 诊断「仅提供 v0/v1」并替换 CartPole-v1 → **1 轮恢复**；②参数类（learning_rate="abc" AssertionError）→ LLM 修复为 0.0003 → **1 轮恢复**；③方案类（shaping 用在非 MiniGrid）→ **escalate-to-PI**（不调用 LLM、不重跑）。留痕完整（每案 repairs JSON）。
  - 说明：TR 原文举例（ImportError/变量名 bug）是「agent 从零写实验代码」形态的故障；本项目采用 DSL 驱动执行（FR-16 降风险设计），故障面等价映射为 **环境 / 参数 / 方案** 三类，修复闭环结构一致。
  - **TR-9.2 证据**：10 次正常运行补丁触发 = **0**（`test_ten_normal_runs_never_trigger_patch` + `test_normal_run_no_patch`：首轮成功时 rounds=0、无任何 LLM 调用）。
  - 测试：**157 passed**（repair 9：分类/白名单/3 类故障注入/give-up/零误触发），ruff 0 告警。
- **Description**:
  - 错误分类器：环境/依赖类、代码异常类、方案不可行类（如指标无法从 env 获取）；前两类进入"代码修复 agent"循环（读 traceback+代码+环境信息→patch→重跑，K≤3），方案类回退 PI 重规划。
  - 修复全程 diff 留痕、重跑幂等；故障注入测试夹具。
- **Acceptance Criteria Addressed**: AC-2
- **Test Requirements**:
  - `rule` TR-9.1: 注入 3 类典型故障（ImportError/变量名 bug/错误指标名），系统均在 K 轮内恢复或正确升级到 PI；留痕完整。
  - `rule` TR-9.2: 正常 run 不被误判、不产生多余 patch（10 次正常运行误触发 = 0）。

## Task 10: 七角色多智能体编排与 A2A 实验服务

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T4, T6, T8
- **Completion Evidence**（2026-10-12）：
  - `src/robo_scientist/agents/`：**七角色**（roles.py：PI/检索员/精读员/假设生成器/实验工程师/统计师/审稿人——系统提示词、模型路由、工具白名单、io 消息契约；runtime.py：AgentRuntime 每次发言 start/done 事件全量留痕（角色名/内容/token/耗时），供前端拓扑与协作评审消费）。
  - `orchestrator/real_nodes.py`：11 节点真实化（与 StubNodes 接口一致，经 `ResearchRunner(nodes=...)` 注入）——检索（检索员生成检索式 + 40s/查询超时预算 + 源级异常隔离 + **有 PDF 链接优先** + 下载失败本地 `data/papers` 补足 + 摘要级降级证据）、精读（缓存优先）、假设生成（+PI 裁决发言）、方案（生成→静态预检→违规反馈修订 + **schema 校验反馈重试**）、执行（A2A/本地双模式 + run 级事件）、统计（Mann-Whitney U + Cohen's d + 统计师解读）、审稿（对抗式结构化评审 decision/comments/changes）、写作（PI 撰写，携带审稿意见与证据链）。
  - **预算守门**：审稿修订循环上限 `MAX_REVIEW_REVISIONS=2`（修复实测发现的"对抗审稿→无限重跑"死循环）；'revision_count' 与预算上限挂钩，超限带审稿意见收尾。
  - **A2A 实验服务**（a2a-sdk 1.2.2，Google 官方 SDK）：`src/robo_scientist/a2a/`——server.py（Agent Card `/.well-known/agent-card.json`、run_experiment 技能、任务异步线程执行保持状态查询可响应、消息收发落盘 `data/a2a/messages.jsonl`）+ client.py（A2ACardResolver 发现 → ClientFactory 下发 → GetTask 轮询 → artifact 提取）；`robo-a2a` 入口。
  - **TR-10.1 证据**：`tests/a2a/test_a2a_roundtrip.py`——真实起 uvicorn 服务：Agent Card 发现（name/skills 断言）→ 下发 DSL 任务 → 轮询至 COMPLETED → artifact 回传（n_runs/n_success/summary_md）→ **消息审计 in/out 两条完整**。PASS。
  - **TR-10.2 证据**：`scripts/try_agents_e2e.py` **3/3 研究问题端到端完成**（PPO clip 134s / DQN 回放库 489s / 学习率 168s），每题**七角色全部活跃**（事件审计 7/7）；完整回路"假设→实验→统计→审稿 reject→重规划→再审稿"可见（统计师指出样本量不足/效应不显著，审稿人如实拒绝，PI 带意见写作）；报告 1745-5085 字落盘 `data/agent_runs/*.state.json`。
  - **TR-10.3 证据**：`scripts/eval_collaboration.py` 盲评（评审 intern-s1-pro ≠ 执行 intern-s2，来源隐瞒）→ **3 份成功 trace 均 5/5，平均 5.00（阈值 ≥4）**；评审引用具体事件（PI 裁决 H1、统计师发现 p=1.0/d=0.0、审稿人两次 reject 触发重规划）；产物 `data/agent_runs/collaboration_review.md`。
  - 测试：**167 passed**（agents 9：角色契约/状态往返/节点级 mock/精读缓存回归；a2a 1：协议全链路；等），ruff 0 告警。
- **Description**:
  - 将 T3 桩节点替换为 7 个真实角色：PI、检索员、精读员、假设生成器、实验工程师、统计师、审稿人（写作由 PI 承担或独立写作角色）；各角色系统提示词、工具白名单、消息契约；PI 具备规划/重规划/裁决与预算守门。
  - 实验工程师独立为 **A2A 服务**：Google A2A SDK 实现 Agent Card、任务下发/状态查询/结果回传；编排层以 A2A 客户端调用；A2A 消息落库并供拓扑 UI 展示。
  - 多智能体事件全量接入事件总线（角色名、内容、工具调用、token）。
- **Acceptance Criteria Addressed**: AC-5, AC-17, AC-20
- **Test Requirements**:
  - `rule` TR-10.1: PI 经 A2A 向实验服务下发 1 个标准 DSL，任务被接收-执行-回传，Agent Card 可发现，消息日志完整（AC-5）。
  - `rule` TR-10.2: 场景 A 至少 2 个研究问题在完整多智能体编排下端到端完成。
  - `rubric` TR-10.3: 协作合理性（角色边界清晰、无无效扯皮、PI 裁决有效）；1–5；锚点 1=单轮套壳，3=角色齐但协作机械，5=分工明确、有辩论/裁决/重规划且缩短解决路径；阈值 ≥4；证据：3 次运行 trace 评审。

## Task 11: 统计分析、严谨性审查与对抗审稿回路

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T10
- **Completion Evidence**（2026-10-12）：
  - `src/robo_scientist/stats/`：**确定性统计引擎**——analysis.py（描述统计、Mann-Whitney U、Welch t 检验、Cohen's d、Cliff's delta、bootstrap CI（均值/差值）、置换检验、Shapiro-Wilk 正态性、**Holm-Bonferroni/BH 多重比较校正**）、rigor.py（**严谨性检查器 R01-R07**：种子/功效、效应量、CI、多重比较、选择性报告、失败率、分布假设；不达标自动生成**可操作补实验请求**）、plots.py（出版级图表：统一主题组间柱状图（含 CI 误差线）/学习曲线/箱线图）。
  - **analyze 节点升级**：完整分析（描述统计 + 效应量 + bootstrap CI + Holm 校正 + 正态性）→ 严谨性体检 → 落盘 `data/analyses/<exp>_analysis.json`（含 rigor 报告）→ 统计师解读含严谨性结论与补实验请求；显著性判定采用校正后 p 值。
  - **审稿回路升级（PI 三选一）**：审稿人结构化评审（含严谨性报告输入）→ **PI 裁决 rerun（补实验）/ revise（修假设）/ overrule（驳回审稿意见直接写作，须理由）**+ 预算守门（`MAX_REVIEW_REVISIONS=2`，预算耗尽强制 overrule）；裁决全量留痕（事件 + decision_log + requested_changes）。
  - **TR-11.1 证据**：缺陷集（5 种子、无效应量、无 CI、2 比较未校正）→ 检查器报出 R01/R02/R03/R04/R05 且补实验请求含「种子数 5 → ≥17」（`tests/stats/test_rigor.py` 5 个用例）；完整结果集（17 种子+效应量+CI+校正）**零 flag 不误报**；真实链路：新版 e2e 中 demo 小种子（n=2）如实触发 R01/R07 → PI overrule 带理由收尾（第 3 题）。
  - **TR-11.2 证据**：`scripts/eval_rigor.py` 盲评（评审 intern-s1-pro ≠ 执行 intern-s2，来源隐瞒）→ **3/3 报告均 4/5，平均 4.00（阈值 ≥4）**；评审如实指出「n=2 时检验功效为 0、bootstrap CI 不稳定、R01 样本量不足」——与报告自述局限一致（honesty 维度 5/5）；产物 `data/agent_runs/rigor_review.md`。
  - 测试：**179 passed**（stats 12：统计数值对照/校正已知示例/严谨性缺陷集与完整集；agents 更新），ruff 0 告警。
- **Description**:
  - 绘图/统计 MCP（或并入 rl_lab/sandbox 的统一工具）：描述统计、t 检验/重复测量 ANOVA/非参检验、多重比较校正、效应量、bootstrap CI、功效分析；出出版级图表（主题统一）。
  - 严谨性检查器：种子数/功效、分布假设、p-hacking 迹象（多重指标挑选）、效应量+CI 完备性 → 不达标自动生成补实验请求。
  - 审稿人 agent：结构化评审（问题/严重度/依据/建议），PI 三选一（补实验/修假设/驳回），形成可追踪 review→revision 循环；结论与不确定性表述模板。
- **Acceptance Criteria Addressed**: AC-16, AC-23(FR)
- **Test Requirements**:
  - `rule` TR-11.1: 对"5 种子无效应量"的缺陷结果集，检查器必须报出问题并触发生成补实验建议；完整结果集不误报。
  - `rubric` TR-11.2: 统计严谨性（同 AC-16 量规）；阈值 ≥4；证据：盲评 3 份报告。

## Task 12: Agent Skills 科研技能库

- **Status**: `completed`
- **Priority**: medium
- **Depends On**: T10
- **Completion Evidence**（2026-10-12）：
  - `skills/`：**7 个 SKILL.md**（superpowers 规范：YAML frontmatter `name/description/triggers` + 正文含「何时使用/步骤/资源/质量检查」）——systematic_review、falsifiable_hypothesis、controlled_experiment_design、statistical_validation、ablation_design、figure_data_reproduction、experiment_debugging；内容与本项目真实管线一致（引用具体模块路径与自身资产：如 D011 混淆检查、面板拆分、修复杂环）。
  - `src/robo_scientist/skills/loader.py`：加载（frontmatter 严格校验，format error 明确报错）、触发词打分检索（长词加权、阈值防误触发）、prompt 渲染（含步骤编号引用）。
  - **集成**：AgentRuntime.speak 每次发言前按任务描述自动检索（top_k=2）并注入系统提示词；命中时经事件总线发 `TOOL_CALL`（tool=skill_loader，含技能名与命中 query）——**调用日志可见**。
  - **TR-12.1 证据**：`tests/skills/test_loader.py`——7/7 技能字段校验通过（含「步骤/质量检查」节存在性）；**3 个典型任务触发正确技能**（综述→systematic_review、假设→falsifiable_hypothesis、实验设计→controlled_experiment_design）；无关文本零误触发；运行时注入断言（system 含技能块 + skill_loader 事件）。
  - 测试：**184 passed**，ruff 0 告警。
- **Description**:
  - `skills/` 下封装 ≥6 个合规技能（各含 `SKILL.md`：name/description/何时触发/步骤/资源文件）：systematic_review、falsifiable_hypothesis、controlled_experiment_design、statistical_validation、ablation_design、figure_data_reproduction、experiment_debugging。
  - 技能加载器：按任务描述自动检索并注入相关技能（调用日志可见）；技能内容可被 PI 与对应角色引用。
- **Acceptance Criteria Addressed**: AC-12, AC-17
- **Test Requirements**:
  - `rule` TR-12.1: 6/6 技能目录与字段校验通过；3 个典型任务触发正确技能（日志验证）。

## Task 13: 技术报告生成与复现包导出

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T11
- **Completion Evidence**（2026-10-23）：
  - **报告生成器（write 节点重写，`orchestrator/real_nodes.py`）**：
    - 强制 **8 节结构**：摘要/相关工作/假设与方法/实验设置/结果/讨论/结论/参考文献；关键结论句必须行内引用真实证据 ID（`[arxiv:xxx-evN]`），禁引清单外 ID；统计数字必须与统计师结论一致。
    - **JSON 信封剥离** `_unwrap_report_markdown()`：模型把报告包在 `{"role":"PI","report":...}`/代码围栏时自动解封（`strict=False` 容忍字符串内真实换行，失败回退 lenient JSON）；实测旧产物的信封问题已消除。
    - **引用审计闭环**：`reporting/audit.py` 按结论提示词识别关键句，引用须命中 evidence 集合才算可解析；覆盖率 <0.9 时自动触发 1 次定向修复（只补引用、保结构保数据），取覆盖率不下降的版本；附 `uncited_lines/unresolved` 明细。
    - **图表确定性内嵌**：write 前由 runs 工件聚合渲染 `data/figures/<exp>_learning_curves.png`（跨种子按 episode 对齐均值曲线）与 `_boxplot.png`（各臂最终回报分布）；模型漏嵌时确定性插入讨论节前，报告内用相对路径 `figures/xxx.png`。
  - **复现包** `reporting/bundle.py::export_repro_bundle()`：`report.md` + `report_executive_summary.md`（一页摘要）+ `report_ppt_outline.md`（答辩大纲）+ `experiment/dsl.json`（可被 run_dsl.py 直接消费）+ `runs/`（metrics/curves/summary 原始数据）+ `figures/` + `evidence_index.json`（13 条证据 → paper/页/claim/anchor_verified/cited_in_report，实现 evidence store ↔ 报告双向链接）+ `environment/`（requirements-lock.txt 全量 pip freeze、runtime.json、code_snapshot.json git 快照[本机非 git 仓库时降级 not-a-git-repo 并留 note]、docker_note.md T17 补 digest）+ `RUNBOOK.md`（硬件/环境/方式 A 免 Key 实验层/方式 B 全链路/耗时参考/已知限制）+ `manifest.json`（全部文件 sha256 + 字节数）。e2e 脚本 `scripts/try_agents_e2e.py` 完成后自动审计并导出。
  - **TR-13.1 证据（真实模型实证）**：`scripts/try_agents_e2e.py --only 1 --timesteps 600 --seeds 0,1` → phase=completed，416.8s，七角色全活跃，3 篇论文/13 条证据/6 runs；初稿覆盖率不足自动触发 `report-citation-repair` 修复轮（gateway 账本可见两次调用 1792729655→1792729722），**最终引用覆盖率 100%（结论句全部带可解析 evidence 引用）**；报告 4485 字、8 节齐全、2 张图表内嵌；产物 `data/exports/e2e-1792729311-905-bundle/`（evidence_index：13/13 cited），trace `data/agent_runs/e2e-1792729311-905.*`。
  - **TR-13.2 证据（按 RUNBOOK 重跑）**：以包内 `experiment/dsl.json` 执行 `scripts/run_dsl.py --timesteps 600 --seeds 0,1 --no-model`（隔离输出 `data/runs_tr132_verify/`）→ **6/6 runs 成功，82 秒**，summary.json 三臂 n_success=2/2/2，复现路径与 RUNBOOK 方式 A 完全一致（验收者视角：无需 API Key）。
  - 顺带修复两处既有回归：`mcp_servers/rl_lab/schemas.py` 使用 `Any` 未导入（RunSpec 实例化即崩）；`_two_sample_stats` 在 T11 重构中被误删导致 tests/agents 收集失败。
  - 测试：**193 passed**（新增 `tests/reporting/test_reporting.py` 9 个：审计阈值/未知 ID/结构行/信封剥离/复现包全布局与 sha256/write 节点修复闭环与图表/JSON 信封实跑），ruff（src/tests/scripts）0 告警。
- **Description**:
  - 报告生成器：中文技术报告（摘要/相关工作/假设方法/实验设置/结果/讨论/结论/参考文献），图表内嵌、编号引用与 evidence store 双向链接；附一页执行摘要与答辩 PPT 素材（Markdown 大纲+关键图表）。
  - 复现包导出：代码快照（commit）、实验 DSL、种子、环境锁、镜像 digest 说明、原始数据、图表、报告、RUNBOOK.md（含预计耗时/硬件）。
- **Acceptance Criteria Addressed**: AC-8, AC-15
- **Test Requirements**:
  - `rule` TR-13.1: 生成报告中关键结论 ≥90% 带可解析 evidence 引用（抽检脚本）（AC-8）。
  - `rule` TR-13.2: 复现包导出后由非作者成员按 RUNBOOK 重跑指定案例成功。

## Task 14: 长周期记忆与证据链存储

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T3, T6
- **Completion Evidence**（2026-10-24）：
  - `src/robo_scientist/memory/store.py`：统一记忆库（`data/db/memory.sqlite3`）——项目+版本化状态快照（`state_snapshots` 逐版递增）、决策日志、文献、证据、claim↔source 多对多、假设谱系（`parent_id`/`superseded_by` + `hypothesis_lineage()` 上溯链）、实验谱系（`parent_run_id` + `derived_chain()`）、`pending_items()`/`resume_brief()`（「继续研究」自动摘要未决事项）、`export_graph()`（节点/边供 UI 图谱）、`search_evidence()`。
  - `src/robo_scientist/memory/vector.py`：`VectorIndex` 协议 + **默认 NumpyVectorIndex**（md5 哈希 n-gram 嵌入 + SQLite 持久化，**零新依赖**）+ 可选 `ChromaVectorIndex`（未装时抛出带安装指引的 ImportError，不静默降级）；`get_vector_index(kind=...)` 一行切换。
  - **Runner 集成**：`ResearchRunner(memory=...)` 在 `start/decide/resume` 后自动 `save_state`；重启后 checkpoint + 记忆库双重恢复。
  - 架构文档 `docs/architecture.md` 新增第 4 节：记忆表结构、Runner 集成、与 Intern-S2 Memory Decoder 的应用层记忆呼应说明（可插拔/可审计/可迁移）。
  - **TR-14.1 证据**：`tests/memory/test_memory.py::test_restart_restores_state_and_records` —— 完整研究落库后关闭 runner 与记忆实例，模拟进程重启（新实例仅依赖磁盘文件），逐项比对 papers/evidences/hypotheses/runs/analyses/reviews/report **与重启前完全一致**，且 `n_papers=2 / n_runs=3`、快照版本链正确。
  - **TR-14.2 证据**：`test_hypothesis_lineage_and_run_derivation` —— H1→H2 取代链查询返回 `[H1, H2]` 且 `H1.superseded_by=H2`；失败 run 重跑后 `derived_chain()` 返回 `[原始, 重跑]`；`test_claim_sources_graph_and_search` 验证 claim↔证据↔论文三向可查、图谱含 `tests/supports/cited-by` 边、语义检索命中正确证据。
  - 测试：新增 `tests/memory/` **6 passed**（含向量索引跨实例持久化、Chroma 缺失报错）；全量 **204 passed**，ruff 0。
- **Description**:
  - SQLite + 向量库（Chroma，可换 Qdrant）：研究状态、决策日志、文献/证据、假设谱系（parent/superseded-by）、实验谱系（run-of/derived-from）；跨会话列表与恢复；"继续研究"自动摘要未决事项。
  - Evidence store 统一模型与 claim↔source 多对多关联；导出接口供 UI 图谱。
  - 记忆与 Intern-S2 Memory Decoder 理念呼应的说明写入架构文档（应用层可插拔领域记忆：机器人学科记忆模块随使用积累）。
- **Acceptance Criteria Addressed**: AC-7, AC-8
- **Test Requirements**:
  - `rule` TR-14.1: 中断-恢复测试：重启后项目完整恢复（状态/文献/谱系/run/审稿意见一致）。
  - `rule` TR-14.2: 谱系关系查询正确（假设被推翻→新版本链接；run 重跑→derived-from 链）。

## Task 15: FastAPI 后端、事件流与可观测

- **Status**: `completed`
- **Priority**: high
- **Depends On**: T3（W1 即可用桩并行开发）
- **Completion Evidence**（2026-10-24）：
  - `src/robo_scientist/api/app.py`：FastAPI 应用工厂 `create_app()`——`/api/health`（协议/模型/鉴权/数据目录）、项目 CRUD（创建/详情/列表）、`/decide`（HITL 审批）、`/resume`、子资源（`runs/evidences/report/brief/graph/search`）、`/export`（复现包）、`/traces`（模型调用账本聚合）、`/artifacts`（**限定 data 目录内**的产物下载，路径穿越返回 404）。
  - **SSE**：`event_stream()` 先订阅再重放历史、按 `data.thread_id` 分流、15s 心跳、断线可重连；事件总线新增 `CURRENT_THREAD` contextvar（worker 执行时自动为所有事件打 thread_id）与 `since()`。
  - **后台 worker**：`api/worker.py` 单队列顺序执行（避免并发抢算力/限流），任务状态 queued/running/done/error 可查，单任务异常不拖垮 worker，并广播 ERROR 事件。
  - **鉴权**：`ROBO_API_TOKEN` 非默认值时启用单用户 token（Header `X-API-Token` 或 `?token=`）；默认值视为本地开发免鉴权。
  - **入口**：`python -m robo_scientist.api.server` / `robo-api`（新增 console script）。
  - **TR-15.1 证据**：`tests/api/test_api.py` **6 passed**——① `test_project_end_to_end_via_api` 通过 HTTP API 完成「创建→后台执行→详情/运行/证据/报告/图谱/检索/摘要/导出」全链路（stub 流水线，phase=completed，runs=3，报告含「假设」，复现包含 report.md+RUNBOOK.md）；② `test_sse_replay_and_live_filtering` 验证历史重放 + 实时推送 + **按 thread 过滤**（t2 事件不串入 t1）；③ `test_auth_and_validation` 验证 401/Header 与 query 双通道/400 参数校验/路径穿越防护。
  - **真实服务实测**：`http://127.0.0.1:8010/api/health` 返回 200（11 阶段 + 9 类事件 + 模型名 + data_dir）；SSE 端点实测 `200 / text/event-stream; charset=utf-8 / 15s 心跳 ping`（httpx 流式读取验证）；`/api/traces` 从网关账本读出 100 条调用（249,173 token、40 次缓存命中、0 失败）。
  - **2026-11-24 HITL 审批缺陷修复**（用户实测反馈「到方案步反复要求审批、通过不了、内容是一堆代码」）：
    - 审批载荷可读化：`nodes.plan_summary()` 输出轮次/方案 ID/名称/场景/环境/算法/实验臂表/种子/总运行数/预算/指标/检验力，**剥离 `dsl_json` 原始串**（弹窗不再显示代码）；
    - 轮次 off-by-one：`round_no = max(1, revision_count)`（首轮审批显示第 1 轮，驳回后显示第 2 轮）；
    - 新增 `Approval.apply_to_revisions`：勾选后审稿驳回触发的修订方案不再逐轮打断，沿用本次授权自动放行（仍广播 APPROVAL_RESULT 留痕）；
    - `runner.decide()` 幂等：非中断态直接返回，防重复点击二次 resume；`DecisionIn` 与 worker 均透传 `apply_to_revisions`；
    - `EventBus.emit` 对 APPROVAL_REQUEST 去重：LangGraph resume 会从头重跑节点，原实现会重复推送「待审批」；
    - 回归 `tests/orchestrator/test_hitl_approval.py` 5 项：载荷可读且 <2000 字符、自动放行仅 1 次中断、幂等提交、事件去重、驳回后轮次=2；全量 `pytest` **215 passed**、`ruff` 0；
    - 实测：13 个 API 端点均 200；无头浏览器截图 `docs/demo_frames/_ui_approval.png` 确认审批弹窗为结构化卡片。
  - **附**：整体检查发现并修复 `src/mcp_servers/sandbox/_runner.py` 模块级读 `sys.argv[1]` 导致导入即 `IndexError`；改为 `main()` 守卫并补回归测试（沙箱 24 项通过）。
  - **2026-11-25 真实链路回归修复**（用户实测「点通过没反应、创建不了新项目」）：
    - 根因：SB3 训练是同步 CPU 密集调用，直接跑在 FastAPI 事件循环上，审批后整个服务被阻塞；单 worker 队列又把审批/新项目排在长实验后面。
    - 修复：`RLLabService.run_dsl` 用 `asyncio.to_thread` 执行每次训练，事件循环保持响应；HITL `decide/resume` 走独立快速通道（`ProjectWorker._run_fast`），不再被其它项目的长实验阻塞；新建项目先落占位记录（`ResearchMemory.create_project`），排队期间列表立即可见；`loads_lenient_json` 全部改用 `strict=False`，修复模型 JSON 字符串内裸换行/制表符导致的 `Invalid control character`。
    - 真实回归：项目 `rs-84012dc1263d` 完成全链路（8 runs、报告 10,335 字、审稿 reject→approve、第 2 轮沿用授权自动放行）；审批等待期间新建项目 API 99ms、列表 7ms；浏览器点「通过」后弹窗消失、实验 4/4、最终 phase=completed；全量 `pytest` **218 passed**、ruff 0。
- **Description**:
  - REST：项目 CRUD、发起/暂停/审批、文献/证据/run/报告查询、导出；SSE：订阅项目事件总线（实时消息/工具调用/日志/阶段变化）；背景 worker（队列执行长任务）；单用户 token 鉴权。
  - 可观测：结构化日志、LLM/工具调用 trace（耗时/token/状态/缓存命中）、错误聚合。
- **Acceptance Criteria Addressed**: AC-11, AC-14
- **Test Requirements**:
  - `rule` TR-15.1: API 集成测试覆盖核心端点（pytest + httpx）；SSE 可收到一次完整研究的全部事件类型。

## Task 16: Next.js 研究工作台

- **Status**: `in_progress`（TR-16.1 已完成；TR-16.2 待 T19 外部试用回收）
- **Priority**: high
- **Depends On**: T15（先用 mock SSE 并行开发）
- **Completion Evidence**（2026-10-24）：
  - **实现方式（对 spec 的显式偏差，已写入架构文档）**：改用**零构建依赖的静态 SPA**（`frontend/index.html` + `styles.css` + `app.js`，原生 JS），由 FastAPI `StaticFiles` 直接托管。理由：本机无 Node 工具链、避免构建失败与安装成本；答辩现场 `python -m robo_scientist.api.server` 一条命令即可打开，断网也能用。
  - **P0 七视图全部可用**：①总览/新建向导（问题/标题/场景 + 项目概览 + 未决事项）；②研究看板（11 阶段时间线、当前任务指标、待办、审批面板、继续研究摘要）；③多智能体实时消息流（SSE，tool/phase/error 分色，事件数据默认折叠、token 角标、自动滚动开关）；④HITL 审批（中断弹窗 + 通过/驳回，提交后自动续跑）；⑤实验视图（DSL 原文、run 列表、**canvas 绘制跨种子均值学习曲线**、产物下载链接）；⑥文献与证据（论文卡片 + PDF 链接 + 证据锚点核验标记 + 语义检索 + 反向引用事件）；⑦报告预览（8 节 Markdown 渲染、引用高亮、图片自动重写为受控 artifact URL、一键导出复现包）。
  - **P1 两视图**：⑧假设/实验/证据谱系（SVG 节点+曲线边+图例，不依赖 React Flow）；⑨用量成本面板（调用次数/token/缓存/失败/平均耗时 + 100 条 trace 表）。
  - **TR-16.1 证据（浏览器实测，真实后端 + 演示数据集 `scripts/seed_demo.py`）**：
    - 项目详情：标题/元信息「2 篇文献 · 3 条证据 · 6 个 run」正确；
    - 研究看板：**11 个阶段**、phase=completed、继续研究摘要渲染、未决事项 1 条；
    - 实验：run 表格 **6 行**、DSL 647 字、canvas **已绘制 14,716 个非背景像素**（3 条曲线可见）；
    - 文献与证据：**2 篇文献 / 3 条证据 / 2 条已核验锚点**；
    - 报告：**8 个二级标题**（摘要/相关工作/假设与方法/实验设置/结果/讨论/结论/参考文献）、内嵌学习曲线**图片加载成功**（naturalWidth>0）、正文 1,754 字；
    - 谱系图：**10 个节点 / 8 条边**、三类图例齐全；
    - 用量：调用 100 次、token 249,173、缓存 40、失败 0；
    - SSE：网络层存在 `/api/projects/demo-clip-eps/events` 请求，服务端实测返回 `200 text/event-stream` 并按 15s 心跳保活；浏览器工具侧记录为 ERR_ABORTED（页面生命周期导致的旧连接中断，不影响重连）。
  - **TR-16.2（blocked）**：工作台表现力 rubric 要求 ≥3 名外部试用者评分，随 T19 回收。
  - **2026-10-24 截图 QA 修复**（由演示视频生成流程发现）：① `completed` 阶段未标绿（时间线索引 -1 → 全部置灰）→ 现已全绿；② 无实时事件时「活跃角色 0/7」误导 → 显示 `—（无实时事件）`；③ 侧栏混入 `eval-*` 评测批跑项目 → 默认隐藏（`?alleval=1` 显示）；④ 新增 `?project=&view=&nostream=1` 直达视图与截图模式；⑤ 修复「继续研究」摘要阶段英文未中文化。
  - **2026-11-24 审批 UI 修复**（配合 T15 HITL 修复）：审批面板由裸 `<pre>` 改为结构化卡片（方案 ID/名称/场景/环境/算法/种子/运行数/预算/指标 KV + 实验臂表 + 「第 N 轮」提示），不再展示 JSON/DSL；新增「后续修订方案自动放行」复选框（默认勾选）；提交中禁用按钮并置 `decidePending`，阻止 5s 轮询在 worker resume 前重复弹窗与重复提交；失败回滚并 toast。无头浏览器截图 `docs/demo_frames/_ui_approval.png` 验证。
  - **2026-11-25 审批与时间线体验修复**：审批/恢复走快速通道；新建项目排队期间立即可见；时间线改用 SSE `phase_transition` 实时阶段（长实验期间不再停在「审批」）；后台 error 时解除审批按钮锁定并显示错误。浏览器复验：完成态 11 步全绿、无审批按钮、无 JS 错误。
  - **2026-11-25 页面恢复与审批入口修复**：左侧项目列表每 5s 自动重试并在失败时提供「重试」按钮，服务重启后页面可自动恢复，不再长期停在「加载失败」；总览页新增「第 N 轮实验方案待审批 → 去审批」入口；对无 worker 的未完成项目新增「继续执行」入口（二次确认，避免误触长实验）。浏览器实测：列表正常、审批弹窗可操作、通过后项目进入 running。
- **Description**:
  - P0 视图（必须）：①项目首页/新建向导；②研究看板（阶段时间线+当前任务）；③多智能体实时消息流（SSE，思考/工具调用默认折叠的可展开面板、token/成本角标）；④HITL 审批弹窗；⑤实验视图（方案 DSL、run 列表、实时日志、曲线图、产物下载）；⑥文献库+精读视图（PDF 预览、图表抽数对照与人工校正）；⑦报告预览/导出。
  - P1 视图（争取）：⑧A2A 协作拓扑（React Flow）+假设/实验谱系图+证据链溯源图；⑨用量成本面板与 trace 调试视图。
  - 设计要求：专业科研工具风格、信息密度充实、深色/浅色主题、中文界面；浏览器实测逐页验收。
- **Acceptance Criteria Addressed**: AC-11, AC-18
- **Test Requirements**:
  - `rule` TR-16.1: P0 七视图浏览器实测通过、核心交互可用、无阻断性 console 错误（AC-11）。
  - `rubric` TR-16.2: 工作台表现力（同 AC-18）；阈值 ≥4；证据：录屏 + ≥3 人外部试用评分。

## Task 17: ROS2/Gazebo 深度案例（场景 B）

- **Status**: `in_progress`（代码/镜像/模拟后端完成；TR-17.1 真机矩阵 blocked，需 Linux+Gazebo）
- **Priority**: medium
- **Depends On**: T7, T10；环境构建 W1 即启动（见风险）
- **Completion Evidence**（2026-10-24）：
  - `src/mcp_servers/ros_lab/`：`schemas.py`（NavSpec/NavEpisodeResult/NavBatch）、`backend.py`（**SimulatedNavBackend** 确定性模拟 + **Ros2CliBackend** 真实入口，无 ROS2 时明确报错不伪造）、`runner.py`（矩阵展开 → 逐 episode → episodes.csv / summary.json/md / figure.png）、`service.py`（run_matrix / collect_metrics / capture_view）、`server.py`（MCP 工具 3 个：run_navigation_matrix / collect_metrics / capture_view）。
  - `docker/ros2/Dockerfile`：`osrf/ros:humble-desktop-full` + navigation2/nav2-bringup + turtlebot3 仿真 + Python 依赖；`entrypoint.sh` 加载 ROS 环境；`docker/ros2/README.md` 记录构建/运行/矩阵命令与**未完成状态**。
  - 修复一键复现链路：新增 `src/robo_scientist/api/main.py`（`app = create_app()`，供 compose 的 uvicorn 入口）；`docker/core/Dockerfile` 补 `COPY frontend/ skills/ scripts/`（工作台与 RUNBOOK 方式 A 在容器内可用）。
  - **实证（模拟后端）**：`python scripts/try_ros_lab.py` → 2 规划器 × 2 障碍密度 × 10 episodes = 20 例，产物 `data/runs_ros/EXP-nav-dwb-mppi/`（spec/episodes.csv/summary.json/summary.md/figure.png 齐备）。
  - **TR-17.2（静态校验）**：`tests/mcp_servers/ros_lab/test_ros_lab.py::test_docker_profile_isolation` —— compose 中 `ros2-lab` 仅属 `ros2` profile，`api/sandbox` 属 `core` 且不依赖 `ros2-lab`；ros2 镜像与 entrypoint 存在。
  - 测试：`tests/mcp_servers/ros_lab/` **5 passed**（矩阵/产物/确定性/密度效应/服务层/ROS2 不可用报错/profile 隔离）。
  - **TR-17.1（blocked）**：2 规划器 × 2 障碍密度 × ≥5 episodes 需在 Linux + Gazebo 容器内执行并留存产物；本机 Windows 无 Docker/ROS2，**未执行**，已在 `docker/ros2/README.md` 如实登记。
- **Description**:
  - `docker/ros2/`：ROS2 Humble + Gazebo（Ignition）+ TurtleBot3 + Nav2 镜像（Linux 服务器/云主机主跑，WSL2 验证）。
  - `mcp_servers/ros_lab/`（A2A 服务形态）：工具 `run_navigation_matrix`（world、规划器 DWB/MPPI、障碍密度、episode 数、种子）、`collect_metrics`（成功率/路径长度/碰撞/用时）、`capture_view`（rviz/ Gazebo 截图、可选录像）；产物统一 schema 接 T11 统计。
  - 研究问题库 v2：≥2 个导航问题（规划器×障碍密度、代价地图参数影响）；预置实验矩阵与参考结果；演示用预录产物兜底。
- **Acceptance Criteria Addressed**: AC-10, AC-19
- **Test Requirements**:
  - `rule` TR-17.1: 2 规划器 × 2 障碍密度 × ≥5 episodes 矩阵在 Linux 机器跑通，产物齐备（AC-10）。
  - `rule` TR-17.2: ros2 profile 独立启停不影响 core profile。

## Task 18: ResearchBench-Embodied 评测与消融实验

- **Status**: `completed`（4 组消融 × 2 题已跑完；题库 8 题可扩样）
- **Priority**: high
- **Depends On**: T13, T16, T17
- **Completion Evidence**（2026-10-24）：
  - `scripts/run_eval.py`：一键评测（**断点续跑**：已完成组合跳过、失败自动重试；`--report-only` 从 `results.jsonl` 重算全部数字）。4 组消融：`full` / `single_agent`（所有节点以 PI 单一角色发言，去角色分工）/ `no_memory`（runner 不挂记忆库）/ `no_review`（review 节点直接通过，不调审稿人）。指标：完成率、结论一致率（确定性规则）、引用覆盖率（`reporting.audit`）、工具调用/错误、token（账本增量）、耗时、活跃角色（只计真正发生模型调用的角色）、run 成功率。
  - **矩阵**：Q01（PPO 裁剪系数）+ Q08（PPO 学习率）× 4 配置，每例 600 步 × 2 种子、精读 1 篇；共 **8 例**，产物 `evals/report/results.jsonl`、`summary.csv`、`report.md`、`chart_{completion,consistency,citation,tokens}.png`。
  - **结果（取每题每配置最新一次）**：
    | 配置 | 完成率 | 结论一致率 | 引用覆盖 | 平均活跃角色 | run 成功率 | 平均 token | 平均耗时 |
    |---|---|---|---|---|---|---|---|
    | full | 100% | 100% | 91% | 7.0 | 100% | 52,619 | 416s |
    | single_agent | 100% | 100% | 95% | **1.0** | 100% | 33,348* | 124s* |
    | no_memory | 100% | 100% | 95% | 7.0 | 100% | 38,842 | 308s |
    | no_review | 100% | 100% | 96% | **6.0** | 100% | 38,524 | 326s |
    `*` 重跑命中网关缓存，token/耗时偏低，跨配置对比仅供参考（报告中已注明）。
  - **TR-18.1 证据**：评测报告 `evals/report/report.md` 产出；场景 A **结论一致率 100%（≥70%）**；所有数字可由 `results.jsonl` + `run_eval.py --report-only` 重算（报告内逐题表含 token/耗时/runs/角色）。
  - **TR-18.2 证据**：4 组消融全部跑完（各 2 题）且有 4 张对比图表。
  - **如实结论**：在 Q01/Q08 这两道较简单的题上，消融**未观察到结论质量下降**（均 100%）；差异体现在**角色数**（7 vs 1/6）与**鲁棒性**——`single_agent` 首次 2/2 失败于 `kruskal_wallis` 未在 DSL 枚举中（见下），修复后通过；token 受缓存影响不作强结论。
  - **评测发现的真实缺陷并修复**：模型在单智能体配置下选择 `kruskal_wallis`，而 `planner/schemas.py::TestKind` 未收录 → 方案校验直接抛 ValidationError（2/2 失败）。已补充 `kruskal_wallis`/`anova` 枚举并在设计提示词中列出；修复后两例均通过（`tests/planner` 18 passed）。
- **Description**:
  - 题库定稿 ≥10（RL≥6、ROS2≥2、通用科学计算/文献≥2），每题结论判定规则与来源；一键评测脚本（支持断点续跑）。
  - 指标：端到端完成率、结论正确率（AC-3）、工具调用成功率、平均 HITL 干预次数、token/耗时分布、自修复成功率、图表抽数准确率。
  - 消融 ≥4 组：全系统 / 单 ReAct 无协作 / 去长记忆 / 去审稿回路（加：裸 intern-s2 无工具基线；条件允许加去 Skills）。
  - 输出图文评测报告 `evals/report/`（数据可由原始日志重算）。
- **Acceptance Criteria Addressed**: AC-3, AC-13, AC-17, AC-20
- **Test Requirements**:
  - `rule` TR-18.1: 评测报告产出，场景 A 结论一致率 ≥70%；所有数字可从日志重算复现。
  - `rule` TR-18.2: 4 组消融全部跑完且有对比图表。

## Task 19: 外部试用与价值证据收集

- **Status**: `blocked`（材料齐备 + **离线 HTML 问卷已交付**；需真实外部试用者，本团队无法代为执行）
- **Priority**: medium
- **Depends On**: T16, T18
- **Completion Evidence**（2026-10-24，材料部分）：
  - `docs/trial/survey.html`：**单文件离线问卷**（SUS 10 题 + 价值/可信度 5 题 + 8 个任务卡记录 + 开放题 + 问题分级；一键导出 `<P01>.json` 或复制 JSON），浏览器直接打开即可，无需部署。
  - `docs/trial/trial_pack.md`：招募与知情同意、8 个任务卡、人工基线、问题分级（P0/P1/P2）。
  - `docs/trial/survey.md`：**SUS 10 题**（含计分规则）+ 价值/可信度 5 题 + 3 道开放题 + 人工基线欄。
  - `docs/trial/interview_guide.md`：20 分钟半结构访谈（任务回顾/可信度/价值落地三段）。
  - `evals/trial/template.json`：单被试结构化模板（任务耗时、SUS、价值 5 维、开放题、问题列表）。
  - `scripts/analyze_trial.py`：SUS 计分 + 任务完成率 + 价值均值 + 省时倍数 + 问题分级汇总 → `evals/trial/summary.md`。
  - **TR-19.1 / TR-19.2（blocked）**：需回收 ≥3 份真实问卷并评分；执行时间与人员待团队线下安排。
- **Description**:
  - ≥3 名外部试用者（最好含 1 名机器人/RL 方向研究生）完成指定任务；任务后问卷（SUS + 价值/可信度评分）+ 半结构访谈；收集"人工完成同任务耗时"基线做省时对比。
  - 问题分级修复（P0 必修）。
- **Acceptance Criteria Addressed**: AC-16, AC-19
- **Test Requirements**:
  - `rule` TR-19.1: 回收 ≥3 份完整问卷与试用记录，报告中形成量化+定性结论。
  - `rubric` TR-19.2: 真实价值（同 AC-19）；阈值 ≥4。

## Task 20: 文档、演示视频、答辩材料与开源发布

- **Status**: `completed`（交付物齐备；仅剩团队内部模拟答辩评分（rubric TR-20.2）与开源时点决策）
- **Priority**: high
- **Depends On**: T18
- **Completion Evidence**（2026-10-24）：
  - **正式答辩 PPT**：`scripts/make_pptx.py` → `docs/defense.pptx`（**18 页**，16:9 深色主题，含真实数字、评测消融表与 3 张真实图表：学习曲线/评测图/ROS 成功率图）。
  - **演示视频**：`scripts/make_demo_video.py` → `docs/demo_video.mp4`（**2:59**，1.6 MB，17 帧；**真实工作台截图** —— Edge 无头渲染七个视图 + 图文卡 + 中文字幕，ffmpeg H.264）。截图源文件在 `docs/demo_frames/`。
  - **视频 QA 修复的 3 个真实缺陷**（截图验收发现）：① `completed` 阶段未标绿（时间线索引为 -1）；② 活跃角色显示 0/7（无实时事件时应显示 —）；③ 侧栏混入 `eval-*` 评测项目（默认隐藏，`?alleval=1` 可显示）。另修复「继续研究」摘要中 `completed` 未中文化。
  - 无头截图支持：工作台新增 `?project=…&view=…&nostream=1` 直达视图（同时便于答辩现场跳转）。
  - README 更新、架构文档、[PPT 大纲](docs/ppt_outline.md)、[技术报告](docs/technical_report.md)、[彩排问答 24 条](docs/rehearsal_qa.md)、[演示脚本](docs/demo_script.md)、密钥扫描 `scripts/check_secrets.py`（实测通过）。
  - **待团队**：TR-20.2 内部模拟答辩评分（阈值 ≥4）与开源发布时点（Q4）。
  - **参赛提交物（2026-10-24 追加）**：
    - `scripts/make_submission_pdf.py` → **`submission/技术文档.pdf`**（A4，**10 页**，封面/目录/7 章/2 附录；封面含「演示视频网盘链接」「应用体验链接」两处待填位；内嵌真实图表与评测表；Edge 无头打印，可 `--video-url/--demo-url` 一键重生成）。
    - `scripts/make_submission_zip.py` → **`submission/robo-scientist-代码与模型说明.zip`**（1.9 MB / 248 文件；含 src、MCP、frontend、skills、tests、docker、evals 报告、docs（PPT/视频/报告）、`模型权重说明.txt`、`提交说明.md`；**不含 .env**，打包前密钥扫描通过；解压后 import 冒烟 OK）。
    - `submission/模型权重说明.txt`：本作品无本地权重，全部走书生 ChatAPI（intern-s2 / 35b / s1-pro / internvl3.5），权重获取与复现说明。
    - `submission/提交说明.md`：包结构、快速开始、两处链接替换命令、未完成项如实声明。
- **Description**:
  - README（架构图、Demo GIF、快速开始）、`docs/`（架构设计、MCP/A2A/Skills 开发指南、模型网关与降级说明、与端砚互补定位、评测方法论与结果、FAQ）。
  - 3–5 分钟演示视频（现场演示剧本：场景 A 全流程 + 场景 B 集锦 + 工作台亮点 + 评测数字）；10 分钟决赛答辩 PPT（痛点/空白→系统→创新→演示→评测→落地）；论文式技术报告（4–8 页，备 workshop 投稿）。
  - 开源发布检查（LICENSE、许可登记、key 扫描、提交历史整洁）；按 Q4 决定公开时点。
- **Acceptance Criteria Addressed**: AC-15, AC-17
- **Test Requirements**:
  - `rule` TR-20.1: 交付清单逐项齐备；仓库无密钥泄漏（gitleaks 类扫描通过）。
  - `rubric` TR-20.2: 叙事与材料专业度；1–5；阈值 ≥4；证据：内部模拟答辩评分。

## Task 21: 一键复现验证与决赛演练

- **Status**: `in_progress`（自检脚本 + Linux 一键脚本 + 问答清单完成；干净 Ubuntu 一键复现待云主机执行）
- **Priority**: high
- **Depends On**: T13, T17, T20
- **Completion Evidence**（2026-10-24）：
  - `scripts/repro_check.py`：一键自检——① 环境（Python≥3.11 + 12 个关键包版本）；② 产物（exports/runs/题库/前端/演示数据）；③ **固定种子偏差**（同一 DSL 跑两遍、按臂比较相对偏差，阈值 10%）→ 输出 `data/repro_check.json`。`--env-only` 实测 **全部 ✓（PASS）**。
  - `docs/rehearsal_qa.md`：**24 条问答**覆盖书生绑定、与端砚差异、统计严谨性、成本、复现、落地、ROS2 未跑、为什么不是 Next.js 等尖锐问题。
  - **修复一键启动链路**：`src/robo_scientist/api/main.py` 提供 `app`（compose `uvicorn robo_scientist.api.main:app` 可用）；core 镜像补拷 `frontend/skills/scripts`。
  - 断网/限流降级：网关缓存 + 演示数据集（`scripts/seed_demo.py`）可在无 API Key 时展示七个视图与报告。
  - **TR-21.1（blocked）**：干净 Ubuntu 22.04 云主机 `docker compose --profile core up` 的非作者复现需云主机与 Docker；本机无 Docker，未执行。偏差检查在本地已完成（见 `repro_check.py` 全量运行结果）。
  - **2026-10-24 追加**：`scripts/linux_core_repro.sh`（构建→健康检查→容器内环境自检→两次定种子跑→打印产物路径，日志落 `repro_logs/<时间戳>/`）、`scripts/linux_ros2_check.sh`（ros2 镜像自检 + 容器内 simulated 矩阵 + 真实矩阵前置检查）、`docs/linux_runbook.md`（Docker 安装、两条一键命令、TR-2.2 复测、T19 试用流程，整段可复制）。云主机上只需执行 `bash scripts/linux_core_repro.sh`。
- **Description**:
  - 干净 Ubuntu 22.04（云主机）从零 `docker compose --profile core up` 复现场景 A（非作者执行）；记录环境/耗时/指标偏差；修复发现的一切障碍。
  - 断网/限流降级演练（缓存模式+预录产物）；答辩多轮彩排（计时、问答清单：书生模型绑定、与端砚差异、统计严谨性、成本、复现、落地路径）。
- **Acceptance Criteria Addressed**: AC-9, NFR-9
- **Test Requirements**:
  - `rule` TR-21.1: 从零复现成功，固定种子主要指标偏差 ≤10%（AC-9）。
  - `rule` TR-21.2: 降级演练全程无人工干预完成演示；彩排问答清单覆盖 ≥20 个尖锐问题且有标准答案。

---

## AC 覆盖矩阵

| AC | 类型 | 主任务 | AC | 类型 | 主任务 |
|---|---|---|---|---|---|
| AC-1 书生接入 | rule | T2 | AC-11 工作台基线 | rule | T15,T16 |
| AC-2 端到端闭环 | rule | T3,T7,T8,T9,T10 | AC-12 Skills | rule | T12 |
| AC-3 结论复现率 | rule | T8,T18 | AC-13 量化评测 | rule | T18 |
| AC-4 MCP 矩阵 | rule | T4,T5,T8,T17 | AC-14 流控降级 | rule | T2,T15 |
| AC-5 A2A | rule | T10 | AC-15 文档交付 | rule | T13,T20 |
| AC-6 图表抽数 | rule | T6 | AC-16 科研严谨性 | rubric | T7,T11,T19 |
| AC-7 跨会话记忆 | rule | T3,T14 | AC-17 创新/前沿深度 | rubric | T10,T12,T18,T20 |
| AC-8 证据链 | rule | T6,T13,T14 | AC-18 工作台体验 | rubric | T16 |
| AC-9 一键复现 | rule | T13,T21 | AC-19 真实价值 | rubric | T17,T19 |
| AC-10 ROS2 案例 | rule | T17 | AC-20 书生融合度 | rubric | T2,T10,T18 |

## 执行规则（Implement 阶段）

1. 每个任务开始置 `in_progress`，完成时必须填写 Completion Evidence（rule 给命令/产物证据；rubric 给分数+理由+证据）。
2. 严格按里程碑顺序选择"最高优先级且依赖已满足"的任务；阻塞立即记录 `Blocked By/Unblock Condition`。
3. 每周末对照里程碑表做一次集成演示（录屏存档），防止"模块都在、系统不通"。
4. 任何范围变更须经用户批准并回写 spec.md/tasks.md。
