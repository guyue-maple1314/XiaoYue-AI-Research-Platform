"""生成参赛提交包（T20 提交物）：代码 ZIP + 模型权重说明 + 提交说明。

用法：python scripts/make_submission_zip.py
输出：submission/robo-scientist-代码与模型说明.zip
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INCLUDE_DIRS = ["src", "scripts", "skills", "frontend", "tests", "docker",
                "evals/question_bank", "evals/report", "evals/trial", "docs",
                "data/plans", "data/runs_ros"]
#: (源路径, 包内路径)：示例复现包，供接收方直接查看产物结构
EXTRA_TREES = [("data/exports/demo-clip-eps-bundle", "data/exports/demo-clip-eps-bundle")]
INCLUDE_FILES = ["pyproject.toml", "README.md", "LICENSE", ".env.example",
                 "docker-compose.yml", ".gitignore"]
EXCLUDE_DIR_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache", "demo_frames"}
EXCLUDE_FILE_NAMES = {".env"}
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{24,}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
]

WEIGHTS_TXT = """模型权重说明
作品：知机 RoboScientist（参赛队伍：多金多参）

1. 本作品不包含、也不分发任何本地模型权重文件。
2. 全部模型推理通过书生大模型官方 ChatAPI 完成，使用模型如下：
   - intern-s2               规划 / 假设裁决 / 报告写作 / 审稿
   - intern-s2-preview-35b   轻量任务与降级链
   - intern-s1-pro           检索式生成
   - internvl3.5-latest      图表 / 截图多模态理解
3. 权重获取方式：请前往书生大模型官方渠道（https://chat.intern-ai.org.cn/ 及官方模型仓库）
   按其许可条款获取；本项目不镜像、不再分发权重。
4. 复现所需：方式 B（全链路）只需在 .env 中配置 INTERN_API_KEY；方式 A（实验层复现，
   run_dsl.py）不需要任何模型与 Key。
5. 若评审核验需要模型 ID 与调用记录：调用账本位于运行期 data/db/gateway.sqlite3
   （call_ledger 表，含模型名、token、耗时、缓存命中、状态）；该文件不随包分发，
   运行 scripts/smoke_models.py 即可重新生成。
"""

SUBMIT_MD = """# 提交说明（RoboScientist / 多金多参）

> 面向评审与试用者：请先看同目录的 **`快速使用.md`**（10 分钟上手），本文件说明包结构与提交口径。

## 一、包内容

| 路径 | 说明 |
|---|---|
| `src/robo_scientist/` | 主包：模型网关、LangGraph 编排、七角色、记忆库、报告/复现包、FastAPI/SSE |
| `src/mcp_servers/` | MCP 工具服务：literature / sandbox / rl_lab / ros_lab |
| `frontend/` | 研究工作台（零构建静态 SPA，FastAPI 直接托管） |
| `skills/` | 7 个 SKILL.md 科研技能 |
| `tests/` | 209 项自动化测试 |
| `evals/` | 题库、评测报告（results.jsonl / report.md / 4 张图）、试用模板 |
| `docker/` | core 与 ROS2 镜像；`docker-compose.yml` 含 core/ros2 profiles |
| `docs/` | 技术报告、架构、彩排问答、试用包与离线问卷、答辩 PPT、演示视频 |
| `scripts/` | 冒烟、端到端、评测、复现自检、演示数据、PPT/视频/提交物生成 |
| `模型权重说明.txt` | 模型清单与权重获取方式（本作品无本地权重） |

## 二、快速开始

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate ; Linux/macOS: source .venv/bin/activate
pip install -e ".[dev,orchestrator,mcp,api,literature,rl]"
copy .env.example .env      # 填入 INTERN_API_KEY
python scripts/smoke_models.py
python scripts/seed_demo.py            # 演示数据（不消耗模型额度）
python -m robo_scientist.api.server    # http://127.0.0.1:8000/
```

无 API Key 也能体验：跑 `seed_demo.py` 后启动服务，九个视图与报告均可浏览；
实验层复现 `python scripts/run_dsl.py --dsl data/plans/q1-ppo-clip-eps_design.json --timesteps 600 --seeds 0,1`。

## 三、已确认链接

- 演示视频（夸克网盘）：https://pan.quark.cn/s/2c1524d00b42

视频链接已写入技术文档。后续如有应用体验地址，可执行：

```bash
python scripts/make_submission_pdf.py --video-url "https://pan.quark.cn/s/2c1524d00b42" --demo-url "https://..."
```

## 四、如实声明（未完成项）

- ROS2 真机 Gazebo 矩阵未执行（本机 Windows 无 Docker/ROS2；镜像与模拟后端已交付）。
- 干净 Ubuntu 云主机一键复现已提供脚本（`scripts/linux_core_repro.sh`），待云主机执行。
- 外部试用（≥3 人）材料与离线问卷已就绪，待回收。
"""


QUICKSTART_MD = """# 快速使用（10 分钟上手）

本包是 RoboScientist 的完整可运行源码。**不需要 GPU、不需要 API Key 也能看全部界面**；
只有「跑一次真实研究」需要书生大模型 Key。

## 0. 环境要求

- Python **3.11+**（3.12 已实测）；内存 8GB 起；无需 GPU。
- 磁盘约 3GB（PyTorch CPU 版占大头）。
- 操作系统：Windows 10/11、Ubuntu 22.04 均可。

## 1. 安装（Windows PowerShell）

```powershell
cd <解压后的 robo-scientist 目录>
python -m venv .venv
.venv\\Scripts\\activate
pip install -e ".[dev,orchestrator,mcp,api,literature,rl]"
```

Linux / macOS：

```bash
cd <解压目录>
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,orchestrator,mcp,api,literature,rl]"
```

国内网络可加镜像：`-i https://pypi.tuna.tsinghua.edu.cn/simple`

## 2. 看界面（不消耗任何模型额度）

```powershell
python scripts/seed_demo.py          # 写入一个已完成的演示研究项目
python -m robo_scientist.api.server  # 默认 http://127.0.0.1:8000/
```

浏览器打开 **http://127.0.0.1:8000/** → 左侧点「（演示）PPO 裁剪系数敏感性」，依次看九个标签：
研究看板 / 实时消息流 / 实验 / 文献与证据 / 报告 / 谱系图 / 用量与追踪。

## 3. 跑实验层复现（不需要 Key，约 2 分钟）

```powershell
python scripts/run_dsl.py --dsl data/plans/q1-ppo-clip-eps_design.json --timesteps 600 --seeds 0,1
```

预期：`6/6 runs 成功`，产物在 `data/runs/EXP-.../`（每个 run 含 metrics.json / curves.csv / figure.png）。
一键自检：

```powershell
python scripts/repro_check.py --env-only
python scripts/repro_check.py --dsl data/plans/q1-ppo-clip-eps_design.json --timesteps 600 --seeds 0,1
```

第二条会跑两遍同样配置并比对偏差（阈值 10%）。

## 4. 跑一次真实全链路研究（需要 Key）

```powershell
copy .env.example .env      # Linux: cp .env.example .env
# 编辑 .env，把 INTERN_API_KEY 换成你的书生 Key（https://chat.intern-ai.org.cn/）
python scripts/smoke_models.py
python scripts/try_agents_e2e.py --only 1 --timesteps 600 --seeds 0,1
```

约 6–7 分钟、4–5 万 token。产物：`data/agent_runs/`（事件 trace 与状态快照）、
`data/exports/`（复现包）。

## 5. 直接看一个复现包长什么样

无需运行，打开 `data/exports/demo-clip-eps-bundle/`：

- `report.md`：8 节技术报告，关键结论行内标注 `[证据ID]`
- `report_executive_summary.md` / `report_ppt_outline.md`：一页摘要 / 答辩素材大纲
- `experiment/dsl.json`：实验方案（可被 `run_dsl.py` 直接消费）
- `runs/`：原始指标与曲线
- `evidence_index.json`：证据 → 论文/页/是否被报告引用
- `RUNBOOK.md`：复现步骤（方式 A 免 Key / 方式 B 全链路）
- `manifest.json`：全量文件 sha256

## 6. 跑测试

```powershell
python -m pytest -q
```

预期约 200 项通过（含网关、编排、七角色、A2A、统计、报告、记忆、API、ROS 矩阵）。

## 7. 常见问题

| 现象 | 处理 |
|---|---|
| 8000 端口被占 | `$env:ROBO_API_PORT='8010'`（PowerShell）后重新启动 |
| 提示模型未配置 / 401 | 只有第 4 步需要 Key；第 2、3、5 步不需要 |
| Linux 沙箱报 pyc 写入失败 | 设置 `export PYTHONDONTWRITEBYTECODE=1` |
| 图表中文显示为方块 | 属字体问题，不影响数据；安装中文字体后重跑即可 |
| 只想跑 ROS2 场景 | 见 `docker/ros2/README.md`；需 Linux + Docker |
| 依赖安装很慢 | 使用清华镜像；PyTorch 会自动装 CPU 版 |

## 8. 文档索引

- `README.md`：项目总览与仓库结构
- `docs/architecture.md`：架构与长记忆/证据链设计
- `docs/technical_report.md`：技术报告（workshop 风格）
- `docs/rehearsal_qa.md`：24 条答辩问答
- `docs/defense.pptx`：18 页答辩 PPT
- `docs/demo_video.mp4`：演示视频
- `docs/linux_runbook.md`：Linux 一键复现 / ROS2 自检 / 部署
- 模型与权重：见 `模型权重说明.txt`（本作品无本地权重，全部走书生 ChatAPI）
"""


def copy_tree(src: Path, dst: Path) -> int:
    n = 0
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if any(part in EXCLUDE_DIR_NAMES for part in rel.parts):
            continue
        if p.name in EXCLUDE_FILE_NAMES:
            continue
        target = dst / rel
        if p.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
            n += 1
    return n


def scan_staging(staging: Path) -> list[str]:
    hits = []
    for p in staging.rglob("*"):
        if not p.is_file() or p.suffix.lower() in {".png", ".jpg", ".pdf", ".zip", ".mp4"}:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if "sk-" in line and any(pat.search(line) for pat in SECRET_PATTERNS):
                hits.append(f"{p.relative_to(staging)}:{i}")
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="submission/robo-scientist-代码与模型说明.zip")
    args = ap.parse_args()

    out = ROOT / args.out
    staging = ROOT / "submission" / "_staging"
    if staging.exists():
        shutil.rmtree(staging)
    pkg = staging / "robo-scientist"
    pkg.mkdir(parents=True)

    total = 0
    for d in INCLUDE_DIRS:
        src = ROOT / d
        if src.exists():
            total += copy_tree(src, pkg / d)
    for src_rel, dst_rel in EXTRA_TREES:
        src = ROOT / src_rel
        if src.exists():
            total += copy_tree(src, pkg / dst_rel)
    for f in INCLUDE_FILES:
        src = ROOT / f
        if src.exists():
            shutil.copy2(src, pkg / f)
            total += 1

    (pkg / "模型权重说明.txt").write_text(WEIGHTS_TXT, encoding="utf-8")
    (pkg / "提交说明.md").write_text(SUBMIT_MD, encoding="utf-8")
    (pkg / "快速使用.md").write_text(QUICKSTART_MD, encoding="utf-8")
    total += 3

    hits = scan_staging(pkg)
    if hits:
        print("✗ 暂存目录发现疑似密钥：")
        for h in hits[:10]:
            print("  ", h)
        return 1

    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(pkg.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(staging))
    shutil.rmtree(staging)

    size_mb = out.stat().st_size / 1024 / 1024
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
    has_env = any(n.endswith("/.env") or n == ".env" for n in names)
    print(f"✓ ZIP：{out}（{size_mb:.1f} MB，{len(names)} 个文件，{total} 个源文件）")
    print(f"  含 .env：{has_env}（应为 False）")
    for key in ("快速使用.md", "模型权重说明.txt", "提交说明.md",
                "data/plans/q1-ppo-clip-eps_design.json",
                "data/exports/demo-clip-eps-bundle/RUNBOOK.md",
                "docs/defense.pptx", "docs/demo_video.mp4"):
        print(f"  包含 {key}: {any(n.endswith(key) for n in names)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
