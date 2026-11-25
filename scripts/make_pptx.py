"""生成决赛答辩 PPT（T20）：18 页，深色主题，内置真实数字与图表。

用法：python scripts/make_pptx.py [--out docs/defense.pptx]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
FONT = "Microsoft YaHei"
BG = RGBColor(0x0E, 0x11, 0x16)
PANEL = RGBColor(0x1B, 0x22, 0x2C)
TEXT = RGBColor(0xE7, 0xEC, 0xF3)
MUTED = RGBColor(0x8B, 0x97, 0xA8)
ACCENT = RGBColor(0x4F, 0x8C, 0xFF)
GREEN = RGBColor(0x55, 0xC5, 0x98)
WARN = RGBColor(0xE2, 0xA3, 0x3E)

W, H = Inches(13.333), Inches(7.5)


def _bg(slide) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = BG


def _box(slide, x, y, w, h, color=PANEL, line=None):
    from pptx.enum.shapes import MSO_SHAPE

    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.color.rgb = line or color
    return shape


def _text(slide, x, y, w, h, text: str, size=18, color=TEXT, bold=False, align=None):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    lines = text.split("\n")
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line
        p.font.size = Pt(size)
        p.font.color.rgb = color
        p.font.bold = bold
        p.font.name = FONT
        if align:
            p.alignment = align
    return tb


def _bullets(slide, x, y, w, h, items: list[str], size=16, color=TEXT, gap=8):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = item
        p.font.size = Pt(size)
        p.font.color.rgb = color
        p.font.name = FONT
        p.space_after = Pt(gap)
    return tb


def _header(slide, title: str, kicker: str = "") -> None:
    _text(slide, Inches(0.6), Inches(0.35), Inches(11.5), Inches(0.5), title, 28, TEXT, True)
    if kicker:
        _text(slide, Inches(0.62), Inches(0.92), Inches(11.8), Inches(0.4), kicker, 13, MUTED)


def _footer(slide, idx: int) -> None:
    _text(slide, Inches(0.6), Inches(6.95), Inches(10), Inches(0.35),
          "知机 RoboScientist · 多金多参 · 兴智杯 AI4S", 10, MUTED)
    _text(slide, Inches(12.2), Inches(6.95), Inches(0.6), Inches(0.35), str(idx), 10, MUTED)


def _pic(slide, path: Path, x, y, w=None, h=None) -> None:
    if path.exists():
        kwargs = {}
        if w:
            kwargs["width"] = w
        if h:
            kwargs["height"] = h
        slide.shapes.add_picture(str(path), x, y, **kwargs)


def build(out: Path) -> int:
    prs = Presentation()
    prs.slide_width = W
    prs.slide_height = H
    blank = prs.slide_layouts[6]
    n = 0

    def slide() -> object:
        nonlocal n
        n += 1
        s = prs.slides.add_slide(blank)
        _bg(s)
        return s

    # 1 封面
    s = slide()
    _text(s, Inches(0.9), Inches(2.2), Inches(11.5), Inches(1.2),
          "知机 RoboScientist", 48, TEXT, True)
    _text(s, Inches(0.9), Inches(3.35), Inches(11.5), Inches(0.7),
          "让 AI 成为机器人学家 · The AI Roboticist", 24, ACCENT)
    _text(s, Inches(0.9), Inches(4.2), Inches(11.5), Inches(0.6),
          "基于书生大模型的机器人学科自主科研智能体", 18, MUTED)
    _text(s, Inches(0.9), Inches(5.4), Inches(11.5), Inches(0.5),
          "多金多参队 · 第三届兴智杯 · 大模型智能体关键能力技术创新赛 · AI4S 方向", 14, MUTED)
    _box(s, Inches(0.9), Inches(5.9), Inches(1.6), Inches(0.06), ACCENT)

    # 2 痛点
    s = slide()
    _header(s, "痛点：一次机器人学研究，以周计", "检索 → 精读 → 假设 → 设计 → 训练 → 统计 → 写作")
    _bullets(s, Inches(0.6), Inches(1.5), Inches(11.9), Inches(4.4), [
        "文献与实验脱节：报告里的结论常常找不到证据锚点，无法回溯到论文页与引文。",
        "统计不严谨：只报 p 值，缺效应量、置信区间与多重比较校正，结论经不起复核。",
        "复现困难：环境、种子、原始数据与图表四件套缺失，换台机器就跑不出同样结果。",
        "重复劳动：同一套流程在不同题目上反复手工执行，人成为流水线瓶颈。",
    ], 18)
    _box(s, Inches(0.6), Inches(5.7), Inches(11.9), Inches(0.9))
    _text(s, Inches(0.85), Inches(5.9), Inches(11.4), Inches(0.6),
          "我们的目标不是「生成论文」，而是产出可被检验、可被复现的结论。", 17, GREEN, True)

    # 3 定位
    s = slide()
    _header(s, "空白与定位", "现有 AI Scientist 面向通用 ML 论文生成；具身智能 Agent 多做控制器")
    _bullets(s, Inches(0.6), Inches(1.5), Inches(11.9), Inches(4.2), [
        "RoboScientist：让 AI「研究」机器人学 —— 把科研方法论编码为系统结构。",
        "与书生·端砚互补：端砚覆盖生命/地球/物质等湿实验闭环；本项目面向「人工科学」（AI/机器人学）。",
        "三个开放：MCP 工具开放、A2A 协作开放、SKILL.md 技能开放；核心编排 harness 无关。",
    ], 18)
    _text(s, Inches(0.6), Inches(5.3), Inches(11.9), Inches(1.4),
          "七角色：PI · 检索员 · 精读员 · 假设生成器 · 实验工程师 · 统计师 · 审稿人", 16, ACCENT)
    _text(s, Inches(0.6), Inches(5.8), Inches(11.9), Inches(0.8),
          "11 节点状态机：intake → search → read → hypothesize → plan → [HITL] → execute → "
          "analyze → review ↔ → write → archive", 13, MUTED)

    # 4 系统总览
    s = slide()
    _header(s, "系统总览", "LangGraph 编排 + MCP/A2A 协议 + 事件总线 + 记忆库 + 复现包")
    cols = [
        ("编排", ["11 节点状态机", "HITL 中断/续跑", "审稿回路上限", "checkpoint + 记忆双持久化"]),
        ("工具", ["文献 MCP（S2/arXiv）", "沙箱 MCP（禁网+限额）", "RL Lab（DSL→矩阵）", "ROS Lab（Nav2 矩阵）"]),
        ("智能", ["七角色分工", "A2A 跨进程实验", "7 个 SKILL.md", "技能自动检索注入"]),
        ("交付", ["8 节技术报告", "行内证据引用", "复现包 + RUNBOOK", "FastAPI/SSE 工作台"]),
    ]
    for i, (title, items) in enumerate(cols):
        x = Inches(0.55 + i * 3.15)
        _box(s, x, Inches(1.5), Inches(2.95), Inches(4.9))
        _text(s, x + Inches(0.2), Inches(1.65), Inches(2.6), Inches(0.4), title, 17, ACCENT, True)
        _bullets(s, x + Inches(0.2), Inches(2.15), Inches(2.6), Inches(4.0), items, 12, TEXT, 10)

    # 5 证据链
    s = slide()
    _header(s, "创新一：证据链闭环", "每条结论都能回到论文页；每条证据都能查到被谁引用")
    _bullets(s, Inches(0.6), Inches(1.45), Inches(11.9), Inches(3.3), [
        "写作强制 8 节结构（摘要/相关工作/假设与方法/实验设置/结果/讨论/结论/参考文献）。",
        "关键结论句必须行内引用真实证据 ID（如 [arxiv:xxx-ev3]）；覆盖率 <90% 自动触发定向修复。",
        "实测：真实端到端报告引用覆盖率 100%（13/13 条证据被引用）。",
        "复现包导出 evidence_index.json：evidence → 论文/页/claim/是否被报告引用，双向可查。",
    ], 17)
    _box(s, Inches(0.6), Inches(4.9), Inches(5.8), Inches(1.6))
    _text(s, Inches(0.8), Inches(5.05), Inches(5.4), Inches(1.3),
          "审计结果随包发布\nmanifest.json（sha256 全量清单）\n审计字段：coverage / unresolved / uncited", 13, MUTED)
    _pic(s, ROOT / "data" / "figures" / "EXP-DEMO-clip_learning_curves.png",
         Inches(6.8), Inches(4.65), w=Inches(5.9))

    # 6 统计严谨性
    s = slide()
    _header(s, "创新二：统计严谨性", "不只给 p 值，给效应量、CI、校正与分布假设")
    _bullets(s, Inches(0.6), Inches(1.45), Inches(11.9), Inches(2.8), [
        "检验：Mann-Whitney U · Cohen's d · Cliff's delta · bootstrap CI · Holm/BH · Shapiro。",
        "严谨性检查器 R01–R07：种子/功效、效应量+CI、多重比较、选择性报告、失败率、分布假设。",
        "不通过 → 生成补实验请求 → PI 三选一裁决（补跑 / 改假设 / 驳回）。",
    ], 17)
    _box(s, Inches(0.6), Inches(4.35), Inches(11.9), Inches(1.6))
    _text(s, Inches(0.85), Inches(4.55), Inches(11.3), Inches(1.3),
          "关键态度：演示预算下统计功效不足时，系统如实输出「未支持假设」并给出补实验建议（R01），"
          "而不是迎合预期写「支持」。这是诚实性证据，不是系统失败。", 15, WARN)

    # 7 对抗与自修复
    s = slide()
    _header(s, "创新三：对抗式审稿与自修复", "红队评审 + PI 裁决 + 故障分类修复")
    _bullets(s, Inches(0.6), Inches(1.45), Inches(11.9), Inches(3.6), [
        "审稿人红队评审（blocking / major / minor），PI 三选一裁决；轮数上限防无限重跑烧预算。",
        "故障分类器：env_dependency / parameter_code / plan_infeasible → 真实 LLM 修复 3/3。",
        "A2A：实验工程师可跨进程部署，协议全链路测试通过；训练放后台线程不阻塞事件流。",
    ], 17)
    _box(s, Inches(0.6), Inches(5.2), Inches(11.9), Inches(0.9))
    _text(s, Inches(0.85), Inches(5.4), Inches(11.3), Inches(0.6),
          "价值：质量约束来自「角色对抗」，而不是单模型自我检查。", 16, GREEN, True)

    # 8 长记忆
    s = slide()
    _header(s, "创新四：长周期记忆与谱系", "应用层记忆：可插拔、可审计、可迁移")
    _bullets(s, Inches(0.6), Inches(1.45), Inches(11.9), Inches(3.9), [
        "状态快照（版本化）+ 决策日志 + 文献/证据 + claim↔source 多对多。",
        "假设谱系（parent / superseded-by）与实验谱系（derived-from）：被推翻与重跑都可追溯。",
        "「继续研究」自动摘要未决事项；进程重启后状态/文献/证据/run/审稿意见完全一致（TR-14.1）。",
        "向量检索可插拔：默认确定性哈希（零新依赖），装 memory extra 一行切 Chroma。",
        "与 Intern-S2 Memory Decoder 呼应：模型读写记忆，而非依赖参数级内部记忆。",
    ], 16)

    # 9 工作台
    s = slide()
    _header(s, "研究工作台：七视图 + 两个进阶视图", "零构建依赖静态 SPA，FastAPI 直接托管；一条命令启动")
    views = [
        "① 总览/新建向导", "② 研究看板（阶段时间线）", "③ 多智能体实时消息流（SSE）",
        "④ HITL 审批弹窗", "⑤ 实验视图（曲线/run/产物）", "⑥ 文献与证据（锚点核验）",
        "⑦ 报告预览与导出", "⑧ 假设/实验/证据谱系图", "⑨ 用量与调用追踪",
    ]
    for i, v in enumerate(views):
        col, row = i % 3, i // 3
        x, y = Inches(0.55 + col * 4.2), Inches(1.6 + row * 1.45)
        _box(s, x, y, Inches(3.95), Inches(1.15))
        _text(s, x + Inches(0.2), y + Inches(0.35), Inches(3.6), Inches(0.6), v, 14, TEXT)
    _text(s, Inches(0.6), Inches(6.1), Inches(11.9), Inches(0.5),
          "浏览器实测：11 阶段时间线 · 6 行 run · canvas 绘制曲线 · 报告 8 节 + 图片加载 · 10 节点图谱 · 100 条追踪",
          12, MUTED)

    # 10 场景 A 结果
    s = slide()
    _header(s, "场景 A：端到端真实研究", "PPO 裁剪系数敏感性（CartPole-v1，3 水平）")
    stats = [("416.8s", "端到端耗时"), ("7/7", "角色活跃"), ("13", "证据条数"),
             ("6/6", "run 成功"), ("100%", "引用覆盖"), ("82s", "复现重跑")]
    for i, (v, k) in enumerate(stats):
        x = Inches(0.55 + (i % 3) * 4.2)
        y = Inches(1.5 + (i // 3) * 1.75)
        _box(s, x, y, Inches(3.95), Inches(1.5))
        _text(s, x + Inches(0.25), y + Inches(0.2), Inches(3.4), Inches(0.7), v, 32, ACCENT, True)
        _text(s, x + Inches(0.25), y + Inches(0.95), Inches(3.4), Inches(0.4), k, 13, MUTED)
    _text(s, Inches(0.6), Inches(5.3), Inches(11.9), Inches(1.2),
          "产物：报告 4485 字（8 节 + 2 图）、13 条证据全部被引用、复现包含 RUNBOOK 与 sha256 清单。\n"
          "如实结论：600 步 × 2 种子下统计不显著 → 报告「未支持假设」并给出补实验请求。", 14, TEXT)

    # 11 评测与消融
    s = slide()
    _header(s, "评测与消融", "2 题 × 4 配置 × 600 步 × 2 种子；所有数字可由日志重算")
    rows = [
        ("配置", "完成率", "结论一致率", "引用覆盖", "活跃角色", "平均耗时"),
        ("full（七角色）", "100%", "100%", "91%", "7", "416s"),
        ("single_agent", "100%", "100%", "95%", "1", "124s*"),
        ("no_memory", "100%", "100%", "95%", "7", "308s"),
        ("no_review", "100%", "100%", "96%", "6", "326s"),
    ]
    tbl = s.shapes.add_table(len(rows), len(rows[0]), Inches(0.6), Inches(1.55),
                            Inches(7.6), Inches(2.8)).table
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            cell = tbl.cell(r, c)
            cell.text = val
            cell.text_frame.paragraphs[0].font.size = Pt(12)
            cell.text_frame.paragraphs[0].font.name = FONT
            cell.text_frame.paragraphs[0].font.color.rgb = TEXT if r else ACCENT
            cell.text_frame.paragraphs[0].font.bold = r == 0
            cell.fill.solid()
            cell.fill.fore_color.rgb = PANEL
    _pic(s, ROOT / "evals" / "report" / "chart_consistency.png", Inches(8.4), Inches(1.5), w=Inches(4.5))
    _text(s, Inches(0.6), Inches(4.55), Inches(11.9), Inches(2.0),
          "如实观察：两道较简单的题上消融未降低结论一致率；差异体现在角色数（7 vs 1/6）与鲁棒性——\n"
          "single_agent 首次 2/2 失败于 DSL 检验枚举缺 kruskal_wallis（已修复并补测试），"
          "说明角色分工承担了对下游的「契约守门」职责。\n"
          "* 重跑命中网关缓存，token/耗时偏低，跨配置对比仅作参考。", 12, MUTED)

    # 12 成本
    s = slide()
    _header(s, "成本与工程", "全部调用走书生竞赛额度；网关账本可查")
    _bullets(s, Inches(0.6), Inches(1.5), Inches(11.9), Inches(3.4), [
        "一次完整研究约 4.3 万 token（检索+精读约占 76%），演示级 600 步训练 82 秒（CPU）。",
        "网关：令牌桶限流 · 指数退避 · 降级链 · 响应缓存 · 全量 token 记账（call_ledger）。",
        "工作台「用量与追踪」直接展示调用次数/token/缓存/失败/平均耗时。",
    ], 17)
    _box(s, Inches(0.6), Inches(5.0), Inches(11.9), Inches(1.0))
    _text(s, Inches(0.85), Inches(5.2), Inches(11.3), Inches(0.6),
          "工程取舍：工作台零 Node 依赖、记忆默认零新依赖 —— 降低答辩现场故障面。", 15, GREEN, True)

    # 13 场景 B
    s = slide()
    _header(s, "场景 B：ROS2 / Nav2（如实说明）", "镜像骨架 + 导航矩阵 MCP + 确定性模拟后端已交付")
    _bullets(s, Inches(0.6), Inches(1.5), Inches(7.2), Inches(3.6), [
        "镜像：ROS2 Humble + Gazebo + TurtleBot3 + Nav2（docker/ros2）。",
        "矩阵：DWB / MPPI × 障碍密度 × episodes；产物 success_rate / path_length / collisions / duration。",
        "模拟后端：2 规划器 × 2 密度 × 10 episodes = 20 例，可离线复现。",
        "未完成：真机矩阵（TR-17.1）需 Linux + Gazebo，本机 Windows 无 Docker/ROS2。",
    ], 15)
    _pic(s, ROOT / "data" / "runs_ros" / "EXP-nav-dwb-mppi" / "figure.png",
         Inches(8.0), Inches(1.5), w=Inches(4.8))
    _text(s, Inches(8.0), Inches(4.5), Inches(4.8), Inches(1.0),
          "成功率对比图（模拟后端）\n真实矩阵待 Linux 云主机执行", 11, MUTED)

    # 14 外部试用
    s = slide()
    _header(s, "外部试用（进行中）", "试用包 / 问卷 / 访谈提纲 / 分析脚本已就绪")
    _bullets(s, Inches(0.6), Inches(1.5), Inches(11.9), Inches(3.6), [
        "8 个任务卡（新建 → 看板 → 消息流 → 审批 → 实验 → 证据 → 报告导出 → 用量）。",
        "SUS 10 题 + 价值/可信度 5 题 + 3 道开放题；半结构访谈 20 分钟。",
        "分析脚本自动产出：SUS 均值、任务完成率、价值评分、省时倍数、P0/P1/P2 问题分级。",
        "当前状态：等待 ≥3 名外部试用者回收 —— 不伪造数据。",
    ], 16)
    _text(s, Inches(0.6), Inches(5.4), Inches(11.9), Inches(0.8),
          "目标：SUS ≥ 70，价值/可信度 ≥ 4/5，并据此修复 P0 问题。", 15, ACCENT)

    # 15 落地
    s = slide()
    _header(s, "落地路径", "从个人科研效率到团队级科研基础设施")
    _bullets(s, Inches(0.6), Inches(1.5), Inches(11.9), Inches(3.8), [
        "阶段一：RL/机器人方向研究生的个人效率工具（省去跑基线、做消融、写报告的重复劳动）。",
        "阶段二：团队私有部署 —— 领域记忆包 + 技能包（按实验室课题积累）。",
        "阶段三：与实验平台集成 —— 端砚的检索结果可作为证据源，本系统负责实验与统计闭环。",
    ], 17)
    _text(s, Inches(0.6), Inches(5.3), Inches(11.9), Inches(1.2),
          "谁会真的用：需要「可审计结论」的研究者与工程团队，而不是只想批量生成文本的人。", 15, GREEN)

    # 16 风险与边界
    s = slide()
    _header(s, "风险、边界与诚实声明", "哪些是我们做到的，哪些还没做到")
    _bullets(s, Inches(0.6), Inches(1.45), Inches(11.9), Inches(4.6), [
        "幻觉控制三道闸：证据引用审计（≥90%）、统计数字一致性、审稿红队 + PI 裁决。",
        "安全：生成代码默认禁网沙箱、非 root、资源限额；API 单用户 token；产物路径限制在 data 目录。",
        "规模限制：当前消融为 2 题 × 4 配置（算力约束）；题库 8 题支持扩样与断点续跑。",
        "未完成项如实登记：ROS2 真机矩阵、Ubuntu 一键复现、外部试用回收、并发压测（等提额）。",
        "边界：不做「无人值守自动投稿」；结论须经研究者审核后使用。",
    ], 15)

    # 17 团队
    s = slide()
    _header(s, "团队与开源", "多金多参队 · Apache-2.0")
    _bullets(s, Inches(0.6), Inches(1.6), Inches(11.9), Inches(3.4), [
        "三条线并行：后端编排/A2A、实验与统计、前端与评测。",
        "交付物：源码 + 复现包 + 评测报告 + 技术报告 + 试用包 + 彩排问答（24 条）。",
        "质量：209 项自动化测试通过、ruff 0 告警、密钥扫描通过、固定种子复现偏差 0.00%。",
    ], 17)
    _text(s, Inches(0.6), Inches(5.2), Inches(11.9), Inches(0.8),
          "第三方许可登记：docs/third_party_licenses.md；提交前运行 scripts/check_secrets.py。", 13, MUTED)

    # 18 金句
    s = slide()
    _text(s, Inches(0.9), Inches(2.6), Inches(11.5), Inches(1.2),
          "我们不制造论文，", 40, TEXT, True)
    _text(s, Inches(0.9), Inches(3.5), Inches(11.5), Inches(1.2),
          "我们制造可被检验的结论。", 40, ACCENT, True)
    _box(s, Inches(0.9), Inches(4.9), Inches(2.2), Inches(0.06), ACCENT)
    _text(s, Inches(0.9), Inches(5.2), Inches(11.5), Inches(0.5),
          "谢谢 · 多金多参队", 16, MUTED)

    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/defense.pptx")
    args = ap.parse_args()
    out = ROOT / args.out
    pages = build(out)
    print(f"已生成 {out}（{pages} 页，{out.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
