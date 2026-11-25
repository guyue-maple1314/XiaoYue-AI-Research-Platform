"""生成参赛技术文档 PDF（T20 提交物）：HTML → Edge 无头打印。

用法：
  python scripts/make_submission_pdf.py
  python scripts/make_submission_pdf.py --video-url "https://pan.xxx/s/yyy" --demo-url "https://..."
输出：submission/技术文档.pdf（A4、白底、含封面/目录/七章/附录与图表）
"""

from __future__ import annotations

import argparse
import base64
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
PLACEHOLDER_VIDEO = "【待填：演示视频网盘链接（≤5 分钟，≥720P）】"
PLACEHOLDER_DEMO = "【待填：应用体验链接（公网可访问）】"


def img64(rel: str) -> str:
    p = ROOT / rel
    if not p.exists():
        return ""
    data = base64.b64encode(p.read_bytes()).decode("ascii")
    return f'<img src="data:image/png;base64,{data}" />'


def build_html(video_url: str, demo_url: str = "") -> str:
    fig_curve = img64("data/figures/EXP-DEMO-clip_learning_curves.png")
    fig_cons = img64("evals/report/chart_consistency.png")
    fig_completion = img64("evals/report/chart_completion.png")
    fig_citation = img64("evals/report/chart_citation.png")
    fig_tokens = img64("evals/report/chart_tokens.png")
    fig_ros = img64("data/runs_ros/EXP-nav-dwb-mppi/figure.png")
    pending = "待填" in video_url
    banner = (
        '<div class="notice">提交前请将封面「演示视频链接」替换为真实地址后重新生成 PDF：'
        '<code>python scripts/make_submission_pdf.py --video-url ...</code></div>'
        if pending else ""
    )
    link_rows = f'<div><b>演示视频（≤5 分钟，≥720P）：</b><br/>{video_url}</div>'
    if demo_url:
        link_rows += (
            f'<div style="margin-top:8pt"><b>应用体验链接：</b><br/>{demo_url}</div>'
        )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8" />
<title>知机 RoboScientist 技术文档</title>
<style>
  @page {{ size: A4; margin: 17mm 15mm 16mm 15mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font: 10.5pt/1.75 "Microsoft YaHei","PingFang SC",sans-serif; color:#1d2530; margin:0; }}
  h1 {{ font-size: 20pt; margin: 0 0 8pt; }}
  h2 {{ font-size: 14pt; margin: 18pt 0 8pt; padding-bottom: 4pt; border-bottom: 1.5pt solid #2563eb; }}
  h3 {{ font-size: 11.5pt; margin: 12pt 0 5pt; }}
  p {{ margin: 5pt 0; text-align: justify; }}
  ul, ol {{ margin: 5pt 0 5pt 18pt; padding: 0; }}
  li {{ margin: 2pt 0; }}
  code {{ background:#f0f3f8; padding:1pt 4pt; border-radius:3pt; font: 9.5pt Consolas,monospace; }}
  pre {{ background:#f6f8fb; border:1pt solid #dbe2ec; border-radius:6pt; padding:8pt 10pt;
         font: 9pt/1.55 Consolas,monospace; white-space:pre-wrap; }}
  table {{ width:100%; border-collapse: collapse; margin: 8pt 0; font-size: 9.5pt; }}
  th, td {{ border: 1pt solid #dbe2ec; padding: 5pt 7pt; text-align:left; }}
  th {{ background:#f0f3f8; }}
  img {{ max-width: 100%; margin: 6pt 0; border: 1pt solid #dbe2ec; border-radius: 4pt; }}
  .cover {{ height: 245mm; display:flex; flex-direction:column; justify-content:center; }}
  .brand {{ font-size: 27pt; font-weight:700; letter-spacing:1pt; }}
  .sub {{ font-size: 13pt; color:#2563eb; margin-top:6pt; }}
  .meta {{ font-size:10.5pt; color:#6b7889; margin-top:18pt; line-height:2; }}
  .links {{ margin-top:22pt; border:1pt solid #dbe2ec; border-radius:8pt; padding:12pt 14pt; background:#f8fafc; }}
  .links div {{ margin: 4pt 0; word-break: break-all; }}
  .tag {{ display:inline-block; background:#eff4ff; color:#2563eb; border-radius:4pt;
          padding:1pt 6pt; font-size:9pt; margin-right:4pt; }}
  .notice {{ background:#fff7e6; border:1pt solid #e2a33e; border-radius:6pt; padding:8pt 10pt;
             font-size:9.5pt; margin: 8pt 0 14pt; }}
  .kv {{ font-size:10pt; }}
  .page-break {{ page-break-before: always; }}
  .cap {{ font-size:9pt; color:#6b7889; text-align:center; margin: 2pt 0 10pt; }}
  .grid2 {{ display:grid; grid-template-columns: 1fr 1fr; gap: 8pt; }}
  .grid2 img {{ margin:0; }}
  .small {{ font-size: 9.5pt; color:#6b7889; }}
</style></head><body>

<!-- ============ 封面 ============ -->
<div class="cover">
  <div class="brand">知机 RoboScientist</div>
  <div class="sub">让 AI 成为机器人学家 —— 基于书生大模型的机器人学科自主科研智能体</div>
  <div class="meta">
    参赛队伍：多金多参<br/>
    赛项：第三届「兴智杯」全国人工智能创新应用大赛 · 大模型智能体关键能力技术创新赛<br/>
    方向：方向 1 · AI4S 科学智能体<br/>
    作品形态：自主科研智能体系统（双实验场景 A/B）+ 开放协议（MCP / A2A / SKILL.md）<br/>
    文档版本：v1.0
  </div>
  <div class="links">
    {link_rows}
  </div>
</div>

<!-- ============ 目录 ============ -->
<div class="page-break"></div>
<h1>目录</h1>
<ol>
  <li>作品概述与差异化定位</li>
  <li>系统架构与研究方法</li>
  <li>关键创新</li>
  <li>评测与实验结果</li>
  <li>复现、部署与演示</li>
  <li>模型清单与权重说明</li>
  <li>开源、合规与风险边界</li>
  <li>附录 A：测试与证据索引</li>
  <li>附录 B：提交物清单与运行指南</li>
</ol>
{banner}

<!-- ============ 1 ============ -->
<h2>1. 作品概述与差异化定位</h2>
<p>RoboScientist 面向机器人学 / 具身智能 / 强化学习方向，接受一个自然语言研究问题，自主完成
「文献检索 → 多模态精读 → 可证伪假设 → 对照实验设计 → 仿真执行 → 统计检验 → 对抗式审稿 →
带证据链的技术报告 → 复现包导出」的完整科研闭环。系统的目标不是生成一篇「看起来像论文」的文本，
而是产出<b>可被检验、可被复现</b>的结论。</p>
<h3>1.1 痛点</h3>
<ul>
  <li><b>文献与实验脱节</b>：报告结论常常无法回溯到论文页与引文，证据链断裂。</li>
  <li><b>统计不严谨</b>：只报 p 值，缺效应量、置信区间与多重比较校正。</li>
  <li><b>复现困难</b>：环境、种子、原始数据与图表四件套缺失。</li>
  <li><b>重复劳动</b>：同一套流程在每道题上手工重做，人成为流水线瓶颈。</li>
</ul>
<h3>1.2 差异化</h3>
<ul>
  <li>现有 AI Scientist 类系统面向通用 ML 论文生成；具身智能方向的 Agent 多是「控制器」。
      RoboScientist 让 AI <b>研究</b>机器人学。</li>
  <li>与书生·端砚互补：端砚覆盖生命/地球/物质等湿实验与大科学装置闭环；本作品面向「人工科学」
      （AI / 机器人学）的可执行、可审计闭环。</li>
  <li>三个开放：MCP 工具开放、A2A 协作开放、SKILL.md 技能开放；核心编排 harness 无关。</li>
</ul>

<!-- ============ 2 ============ -->
<h2>2. 系统架构与研究方法</h2>
<h3>2.1 编排与角色</h3>
<p>LangGraph 状态机包含 11 个节点：<code>intake → search → read → hypothesize → plan →
[HITL] → execute → analyze → review ↔ → write → archive</code>。七角色协作：
<b>PI</b>（规划与裁决）、<b>检索员</b>、<b>精读员</b>（InternVL3.5 图表理解）、<b>假设生成器</b>、
<b>实验工程师</b>（A2A 下发）、<b>统计师</b>、<b>审稿人</b>（红队评审）。审稿回路设有轮数上限，
超限由 PI 做三选一裁决（补跑 / 改假设 / 驳回），避免无限重跑消耗预算。</p>
<h3>2.2 工具与协议</h3>
<table>
<tr><th style="width:20%">层</th><th>内容</th></tr>
<tr><td>MCP 工具</td><td>文献（Semantic Scholar / arXiv / Unpaywall）· 沙箱（禁网 + 资源限额）·
RL 实验（实验 DSL → 臂 × 种子矩阵）· 统计与图表 · ROS2 导航矩阵</td></tr>
<tr><td>A2A</td><td>实验工程师可跨进程部署，任务下发与进度回传，协议全链路测试通过</td></tr>
<tr><td>Skills</td><td>7 个 SKILL.md（系统综述、可证伪假设、对照实验设计、统计验证、消融设计、
图表复现、实验调试），运行时按任务描述自动检索注入</td></tr>
<tr><td>模型网关</td><td>角色路由 · 令牌桶限流 · 指数退避 · 降级链 · 精确缓存 · token 记账
（SQLite 账本）</td></tr>
<tr><td>长记忆</td><td>SQLite 状态快照（版本化）· 决策日志 · 文献/证据 · claim↔source 多对多 ·
假设谱系（取代链）· 实验谱系（重跑链）· 可插拔向量检索</td></tr>
<tr><td>工作台</td><td>FastAPI + SSE + 零构建静态前端（原生 HTML/CSS/JS），九视图</td></tr>
</table>
<h3>2.3 一次研究的数据流</h3>
<ol>
  <li>提交研究问题 → 建立项目状态，事件经 SSE 推送。</li>
  <li>检索员拉取文献 → 精读员用 PyMuPDF + InternVL3.5 抽取证据锚点，写入证据库。</li>
  <li>假设生成器产出候选假设，PI 排序与裁决；方案器产出实验 DSL（臂/种子/功效预注册）→ HITL 审批。</li>
  <li>实验工程师经 A2A 或本地下发 DSL，按矩阵执行并回传指标与产物。</li>
  <li>统计师做完整统计（效应量 / CI / 校正 / 分布假设），严谨性检查器把关。</li>
  <li>审稿人红队评审 → PI 裁决 → 写作（8 节 + 行内证据引用）→ 复现包导出 → 归档。</li>
</ol>

<!-- ============ 3 ============ -->
<div class="page-break"></div>
<h2>3. 关键创新</h2>
<h3>3.1 证据链闭环</h3>
<ul>
  <li>报告强制 8 节结构：摘要 / 相关工作 / 假设与方法 / 实验设置 / 结果 / 讨论 / 结论 / 参考文献。</li>
  <li>关键结论句必须行内引用真实证据 ID（如 <code>[arxiv:xxxx-ev3]</code>）；引用覆盖率低于 90%
      自动触发一次定向修复。</li>
  <li>实测：真实端到端报告<b>引用覆盖率 100%</b>（13/13 条证据被引用）。</li>
  <li>复现包导出 <code>evidence_index.json</code>：证据 → 论文/页/claim/是否被报告引用，双向可查。</li>
</ul>
<h3>3.2 统计严谨性</h3>
<ul>
  <li>检验：Mann-Whitney U · Cohen's d · Cliff's delta · bootstrap CI · Holm/BH 校正 · Shapiro。</li>
  <li>严谨性检查器 R01–R07：种子与功效、效应量+CI、多重比较、选择性报告、失败率、分布假设。</li>
  <li>不通过 → 生成补实验请求 → PI 裁决；<b>结论「未支持假设」也如实报告</b>，不迎合预期。</li>
</ul>
<h3>3.3 对抗式审稿与自修复</h3>
<ul>
  <li>审稿人输出 blocking / major / minor 意见，PI 三选一裁决，轮数上限防无限循环。</li>
  <li>故障分类器（env_dependency / parameter_code / plan_infeasible）→ 真实 LLM 修复 3/3。</li>
</ul>
<h3>3.4 长周期记忆与谱系</h3>
<ul>
  <li>状态快照、决策日志、证据库、假设取代链、实验派生链；「继续研究」自动摘要未决事项。</li>
  <li>进程重启后状态、文献、证据、run、审稿意见<b>完全一致</b>（TR-14.1 实证）。</li>
  <li>向量检索可插拔：默认确定性哈希（零新依赖），安装 memory extra 后一行切换 Chroma。</li>
</ul>
<p class="cap">图 1　各臂平均学习曲线（跨种子按 episode 对齐，演示数据集）</p>
{fig_curve}

<!-- ============ 4 ============ -->
<div class="page-break"></div>
<h2>4. 评测与实验结果</h2>
<h3>4.1 场景 A：端到端真实研究</h3>
<table>
<tr><th>指标</th><th>结果</th><th>说明</th></tr>
<tr><td>端到端耗时</td><td>416.8 秒</td><td>7 角色，1 篇精读，600 步 × 2 种子</td></tr>
<tr><td>活跃角色</td><td>7 / 7</td><td>PI/检索/精读/假设/工程/统计/审稿</td></tr>
<tr><td>证据与运行</td><td>13 条证据 / 6 个 run</td><td>6/6 run 成功</td></tr>
<tr><td>报告</td><td>4485 字 · 8 节 · 2 图</td><td>关键结论引用覆盖率 <b>100%</b></td></tr>
<tr><td>复现</td><td>82 秒 · 6/6 成功</td><td>按 RUNBOOK 方式 A，无需 API Key</td></tr>
<tr><td>固定种子偏差</td><td><b>0.00%</b></td><td>阈值 10%（repro_check.py）</td></tr>
</table>
<h3>4.2 消融实验（2 题 × 4 配置）</h3>
<table>
<tr><th>配置</th><th>完成率</th><th>结论一致率</th><th>引用覆盖率</th><th>活跃角色</th><th>平均耗时</th></tr>
<tr><td>full（七角色）</td><td>100%</td><td>100%</td><td>91%</td><td>7</td><td>416s</td></tr>
<tr><td>single_agent（去协作）</td><td>100%</td><td>100%</td><td>95%</td><td>1</td><td>124s*</td></tr>
<tr><td>no_memory（去长记忆）</td><td>100%</td><td>100%</td><td>95%</td><td>7</td><td>308s</td></tr>
<tr><td>no_review（去审稿回路）</td><td>100%</td><td>100%</td><td>96%</td><td>6</td><td>326s</td></tr>
</table>
<p class="small">* 重跑命中网关缓存，耗时/ token 偏低，跨配置对比仅作参考。所有数字可由
<code>evals/report/results.jsonl</code> 与 <code>python scripts/run_eval.py --report-only</code> 重算。</p>
<div class="grid2">{fig_completion}{fig_cons}</div>
<div class="grid2">{fig_citation}{fig_tokens}</div>
<p class="cap">图 2　完成率 / 结论一致率 / 引用覆盖率 / 平均 token 对比</p>
<p><b>如实观察</b>：在这两道较简单的题上，消融未降低结论一致率；差异体现在角色数（7 vs 1/6）与
鲁棒性——单智能体配置首次 2/2 失败于 DSL 检验枚举缺 <code>kruskal_wallis</code>（已修复并补测试），
说明角色分工承担了对下游的「契约守门」职责。评测规模受算力约束，题库 8 题支持扩样与断点续跑。</p>

<h3>4.3 场景 B：ROS2 / Nav2（如实说明）</h3>
<p>已交付 ROS2 镜像骨架（Humble + Gazebo + TurtleBot3 + Nav2）、导航矩阵 MCP 与确定性模拟后端；
2 规划器 × 2 障碍密度 × 10 episodes 可离线复现。真实 Gazebo 矩阵需 Linux 主机，<b>尚未执行</b>，
本文件不将模拟结果冒充真机结论。</p>
<div class="grid2">{fig_ros}<div class="small">图 3　导航矩阵成功率（模拟后端）<br/><br/>
镜像与矩阵命令见 <code>docker/ros2/README.md</code>；<br/>
Linux 自检脚本：<code>scripts/linux_ros2_check.sh</code>。</div></div>

<!-- ============ 5 ============ -->
<div class="page-break"></div>
<h2>5. 复现、部署与演示</h2>
<h3>5.1 本地一键启动</h3>
<pre>python -m venv .venv &amp;&amp; .venv\\Scripts\\activate
pip install -e ".[dev,orchestrator,mcp,api,literature,rl]"
copy .env.example .env        # 填入 INTERN_API_KEY
python scripts/smoke_models.py
python scripts/seed_demo.py   # 写入演示项目（不消耗模型额度）
python -m robo_scientist.api.server
# 浏览器打开 http://127.0.0.1:8000/</pre>
<h3>5.2 复现包内容</h3>
<p>报告（report.md）· 执行摘要 · PPT 素材大纲 · 实验 DSL · 原始 runs（metrics/curves）· 图表 ·
证据索引（evidence_index.json）· 环境锁（requirements-lock.txt）· 代码快照 · RUNBOOK.md ·
manifest.json（全量 sha256）。</p>
<h3>5.3 一键自检</h3>
<pre>python scripts/repro_check.py --env-only
python scripts/repro_check.py --dsl data/plans/q1-ppo-clip-eps_design.json --timesteps 600 --seeds 0,1</pre>
<p>Linux 云主机：<code>bash scripts/linux_core_repro.sh</code>（构建 → 健康检查 → 环境自检 →
定种子双跑 → 打印产物），详见 <code>docs/linux_runbook.md</code>。</p>

<!-- ============ 6 ============ -->
<h2>6. 模型清单与权重说明</h2>
<table>
<tr><th style="width:32%">模型</th><th>用途</th></tr>
<tr><td>intern-s2</td><td>规划、假设裁决、报告写作、审稿</td></tr>
<tr><td>intern-s2-preview-35b</td><td>轻量任务与降级链</td></tr>
<tr><td>intern-s1-pro</td><td>检索式生成</td></tr>
<tr><td>internvl3.5-latest</td><td>图表/截图多模态理解</td></tr>
</table>
<p><b>权重说明</b>：本作品<b>不包含也不分发任何本地模型权重</b>，全部推理通过书生大模型官方
ChatAPI 完成。复现方式 B（全链路）仅需 <code>INTERN_API_KEY</code>；方式 A（实验层）不需要任何模型。
模型权重请前往书生官方渠道按其许可获取，本项目不镜像、不再分发。详见提交包内
<code>模型权重说明.txt</code>。</p>

<!-- ============ 7 ============ -->
<h2>7. 开源、合规与风险边界</h2>
<ul>
  <li>许可证：Apache-2.0；第三方依赖许可登记在 <code>docs/third_party_licenses.md</code>。</li>
  <li>提交前密钥扫描：<code>python scripts/check_secrets.py</code>（实测未发现泄漏；<code>.env</code>
      为本地配置且已 gitignore，不进入提交包）。</li>
  <li>安全：生成代码默认禁网沙箱、非 root、CPU/内存/超时限额；API 单用户 token；产物下载限制在
      data 目录内，路径穿越返回 404。</li>
  <li>边界：不做「无人值守自动投稿」；研究结论须经研究者审核后使用。</li>
  <li>未完成项如实登记：ROS2 真机矩阵、干净 Ubuntu 一键复现、外部试用回收（≥3 人）。</li>
</ul>

<!-- ============ 附录 A ============ -->
<div class="page-break"></div>
<h2>附录 A：测试与证据索引</h2>
<table>
<tr><th style="width:34%">类别</th><th>内容</th></tr>
<tr><td>自动化测试</td><td><b>209 passed</b>（网关/学术工具/编排/七角色/A2A/统计/报告/记忆/API/ROS 矩阵），
ruff 0 告警</td></tr>
<tr><td>报告引用审计</td><td>真实端到端 100%；评测 4 配置 90–100%</td></tr>
<tr><td>记忆恢复</td><td>重启后状态/文献/证据/run/审稿意见一致（TR-14.1）</td></tr>
<tr><td>谱系查询</td><td>假设取代链 H1→H2；run 重跑派生链（TR-14.2）</td></tr>
<tr><td>API/SSE</td><td>核心端点集成测试 + 事件按 thread 分流 + 实时服务 200 text/event-stream</td></tr>
<tr><td>并发压测</td><td>60 并发 60/60 成功、无 429；429 重试与降级链单测覆盖</td></tr>
<tr><td>工作台</td><td>七视图浏览器实测；九视图含谱系与用量追踪</td></tr>
<tr><td>复现</td><td>RUNBOOK 方式 A 6/6 成功 82 秒；定种子偏差 0.00%</td></tr>
</table>

<h2>附录 B：提交物清单与运行指南</h2>
<table>
<tr><th style="width:36%">文件</th><th>说明</th></tr>
<tr><td>技术文档.pdf</td><td>本文件</td></tr>
<tr><td>robo-scientist-代码与模型说明.zip</td><td>关键代码、测试、文档、评测结果、答辩 PPT</td></tr>
<tr><td>模型权重说明.txt</td><td>模型清单与权重获取方式（本作品无本地权重）</td></tr>
<tr><td>提交说明.md</td><td>目录结构、快速开始、链接填写说明</td></tr>
</table>
<p>快速开始：解压 → <code>pip install -e ".[dev,orchestrator,mcp,api,literature,rl]"</code> →
配置 <code>.env</code> → <code>python scripts/smoke_models.py</code> →
<code>python -m robo_scientist.api.server</code> → 浏览器访问 <code>http://127.0.0.1:8000/</code>。</p>
</body></html>"""


def print_pdf(html_path: Path, out: Path) -> bool:
    edge = next((p for p in EDGE_CANDIDATES if Path(p).exists()), "")
    if not edge:
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    cmd = [
        edge, "--headless", "--disable-gpu", "--no-sandbox", "--no-first-run",
        "--no-pdf-header-footer", f"--print-to-pdf={out}",
        html_path.resolve().as_uri(),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 90
    while time.time() < deadline:
        if out.exists() and out.stat().st_size > 20_000:
            break
        if proc.poll() is not None:
            break
        time.sleep(0.5)
    if proc.poll() is None:
        proc.kill()
    return out.exists() and out.stat().st_size > 20_000


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video-url", default=PLACEHOLDER_VIDEO)
    ap.add_argument("--demo-url", default="", help="可选；留空则封面不出现应用体验链接")
    ap.add_argument("--out", default="submission/技术文档.pdf")
    args = ap.parse_args()

    html = build_html(args.video_url, args.demo_url)
    tmp_html = Path(tempfile.gettempdir()) / "robo_submission_doc.html"
    tmp_html.write_text(html, encoding="utf-8")
    out = ROOT / args.out
    ok = print_pdf(tmp_html, out)
    if ok:
        print(f"✓ PDF：{out}（{out.stat().st_size / 1024:.0f} KB）")
        print(f"  HTML 中间稿：{tmp_html}（改内容后重新生成）")
    else:
        print("✗ PDF 生成失败（检查 Edge 是否存在）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
