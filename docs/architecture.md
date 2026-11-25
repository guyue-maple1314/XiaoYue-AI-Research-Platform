# 系统架构（初版）

> 最后更新：2026-10-11｜对应 spec v0.3

## 1. 分层架构

```
┌────────────────────────────────────────────────────────────────┐
│                     Web 工作台（静态 SPA，零构建依赖）            │
│  项目看板 │ 多智能体消息流(SSE) │ 实验视图 │ 谱系/证据图 │ 审批  │
└──────────────────────────────┬─────────────────────────────────┘
                               │ REST + SSE
┌──────────────────────────────┴─────────────────────────────────┐
│                    FastAPI 后端 (api 层)                        │
├────────────────────────────────────────────────────────────────┤
│                 LangGraph 研究状态机 (harness)                  │
│  intake→search→read→hypothesize→plan→[HITL]→execute→analyze    │
│              →review↔(补实验/修假设)→write→archive              │
├───────────────┬──────────────────────────────┬─────────────────┤
│  进程内 7 角色  │      A2A（跨进程协作）        │  Agent Skills   │
│ PI/检索/精读/  │  实验工程师 A2A Agent ◀────▶  │  SKILL.md ×7    │
│ 假设/统计/审稿 │  (rl_lab / ros_lab 服务)      │  按需自动加载    │
├───────────────┴──────────────┬───────────────┴─────────────────┤
│        MCP 工具层（标准协议，harness 无关，可独立复用）           │
│  literature │ sandbox │ rl_lab │ stats_viz │ ros_lab           │
├──────────────────────────────┴─────────────────────────────────┤
│  模型网关  intern-s2 │ internvl3.5 │ intern-s1-pro │ 35b/mini   │
│  路由 │ 令牌桶限流 │ 重试退避 │ 降级链 │ 缓存 │ token 记账       │
├────────────────────────────────────────────────────────────────┤
│  基础设施  SQLite(checkpoint/账本) │ 记忆库(SQLite+可插拔向量)      │
│            Docker 沙箱/local 后端 │ ROS2+Gazebo(场景 B)          │
└────────────────────────────────────────────────────────────────┘
```

## 2. 一次研究运行的数据流

1. 用户提交研究问题 → `ResearchState` 建项，事件经 SSE 推送。
2. PI 规划 → 检索员经 literature MCP 拉取文献 → 精读员用 PyMuPDF + InternVL3.5 抽图表数据，证据锚点落 evidence store。
3. 假设生成器产出候选假设（PI 排序），方案器产出实验 DSL → HITL 审批。
4. PI 经 **A2A** 向实验工程师服务下发 DSL；后者经 rl_lab/ros_lab MCP 在沙箱执行，流式回传进度与产物。
5. 失败进入自修复循环（代码级 K 轮；方案级回退 PI）。
6. 统计师经 stats_viz MCP 出检验与图表；严谨性检查器把关。
7. 审稿人红队评审 → PI 裁决补实验/修假设/驳回（可多轮）。
8. 写作产出带证据引用的技术报告；复现包导出；状态全部持久化，可跨会话恢复。

## 3. 关键设计原则

- **harness 无关**：工具全 MCP、技能标准 SKILL.md；LangGraph 是默认编排而非绑定。
- **证据先行**：每个 claim 必须绑定 source（文献锚点/抽数记录/run 记录）。
- **降级可用**：30rpm 下限流排队 + 缓存 + 轻量模型；断网时有缓存/预录演示模式。
- **安全隔离**：生成代码默认禁网沙箱、非 root、资源限额；HITL 默认开启。
- **零构建前端**：工作台为原生 HTML/CSS/JS 单页（`frontend/`），由 FastAPI 直接托管；避免 Node 工具链与构建失败风险，答辩现场一条命令即可打开。

## 4. 长周期记忆与证据链（T14）

`src/robo_scientist/memory/` 提供统一记忆库（`data/db/memory.sqlite3`）：

| 能力 | 实现 |
|---|---|
| 项目/状态快照 | `projects` + `state_snapshots`（版本递增，跨会话恢复） |
| 决策日志 | `decisions`（节点/动作/详情逐条落库） |
| 文献与证据 | `papers` / `evidences`，claim↔source 多对多（`claim_sources`） |
| 假设谱系 | `hypotheses.parent_id` / `superseded_by`，`hypothesis_lineage()` 上溯演化链 |
| 实验谱系 | `runs.parent_run_id`，`derived_chain()` 追加重跑链 |
| 继续研究 | `pending_items()` / `resume_brief()` 自动摘要未决事项与下一步 |
| 证据检索 | `search_evidence()`：默认确定性哈希向量（SQLite 持久化，零新依赖），可切 Chroma |

Runner 集成：`ResearchRunner(memory=...)` 在 start/decide/resume 后自动落库，
进程崩溃或重启后由 checkpoint + 记忆库双重恢复（TR-14.1）。

**与 Intern-S2 Memory Decoder 的呼应**：本项目将「记忆」放在应用层——领域记忆
（机器人/RL 实验参数、假设演化、证据锚点）以结构化表 + 向量索引积累，模型只负责
读写记忆而非参数级记忆；因此可插拔、可审计、可迁移（换成 Chroma/Qdrant 只改
`get_vector_index(kind=...)`），并且不依赖特定底座模型的内部记忆机制。

