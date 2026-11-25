"""复现包导出（T13 / TR-13.2）：报告 + 图表 + DSL + 原始数据 + 环境锁 + RUNBOOK + manifest。

产物目录：data/exports/<name>/（可整体打包交付）。
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_cmd(args: list[str], cwd: Path | None = None, timeout: int = 60) -> str:
    try:
        proc = subprocess.run(
            args, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=timeout
        )
        return (proc.stdout or proc.stderr or "").strip()
    except Exception as exc:  # noqa: BLE001 - 环境信息采集失败不阻断导出
        return f"unavailable: {exc}"


def _git_snapshot(repo_root: Path) -> dict[str, Any]:
    commit = _run_cmd(["git", "rev-parse", "HEAD"], cwd=repo_root)
    branch = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    status = _run_cmd(["git", "status", "--porcelain"], cwd=repo_root)
    dirty_files = [ln for ln in status.splitlines() if ln.strip()] if not status.startswith("unavailable") else []
    return {
        "commit": commit.splitlines()[0] if commit and not commit.startswith("unavailable") else "not-a-git-repo",
        "branch": branch if not branch.startswith("unavailable") else "",
        "dirty": bool(dirty_files),
        "dirty_files_sample": dirty_files[:20],
        "note": "dirty=true 表示工作区有未提交改动，复现时以文件快照为准" if dirty_files else "工作区干净",
    }


def _env_lock(repo_root: Path) -> dict[str, str]:
    freeze = _run_cmd([sys.executable, "-m", "pip", "freeze"], cwd=repo_root, timeout=120)
    return {
        "pip_freeze": freeze,
        "python": sys.version.replace("\n", " "),
        "platform": platform.platform(),
        "machine": platform.machine(),
    }


def render_executive_summary(state: dict[str, Any]) -> str:
    """一页执行摘要（确定性拼装：摘要节 + 关键数字 + 诚实局限）。"""
    report_md = ((state.get("report") or {}).get("markdown") or "")
    summary_sec = ""
    for block in report_md.split("\n## "):
        if block.strip().startswith(("摘要", "执行摘要")):
            summary_sec = block.strip()
            break
    meta = state.get("meta") or {}
    hypotheses = state.get("hypotheses") or []
    analyses = state.get("analyses") or []
    a = analyses[-1] if analyses else {}
    rigor = None
    for t in a.get("statistical_tests", []):
        if t.get("name") == "rigor":
            rigor = t
    lines = [
        f"# 执行摘要：{meta.get('title', '研究项目')}",
        "",
        f"- 研究问题：{meta.get('question', '')}",
        f"- 结论判定：{'支持假设' if a.get('supported') else '未支持假设'}（统计师判定）",
    ]
    if hypotheses:
        lines.append(f"- 核心假设：{hypotheses[-1].get('statement', '')[:200]}")
    if rigor is not None:
        flags = rigor.get("flags", [])
        if rigor.get("passed"):
            rigor_text = "通过"
        else:
            codes = "、".join(f.get("code", "") for f in flags)
            rigor_text = f"存在 {codes} 项问题（详见报告讨论节）"
        lines.append(f"- 严谨性体检：{rigor_text}")
        if rigor.get("supplementary_requests"):
            lines.append(f"- 后续动作：{'；'.join(rigor['supplementary_requests'][:3])}")
    if summary_sec:
        lines += ["", "## 报告摘要（原文）", "", summary_sec.split("\n", 1)[-1][:1200]]
    return "\n".join(lines)


def render_ppt_outline(state: dict[str, Any], figures: list[dict[str, str]]) -> str:
    meta = state.get("meta") or {}
    hypotheses = state.get("hypotheses") or []
    return "\n".join([
        "# 答辩 PPT 素材大纲（Markdown）",
        "",
        "## 1. 问题与动机",
        f"- {meta.get('question', '')}",
        "",
        "## 2. 方法：假设与实验设计",
        f"- {hypotheses[-1].get('statement', '')[:180] if hypotheses else ''}",
        "- 实验方案 DSL（臂/种子/功效预注册）见 `experiment/dsl.json`",
        "",
        "## 3. 结果",
        *[f"- 图表：`{f['path']}`（{f['caption']}）" for f in figures],
        "- 统计判定（效应量 + bootstrap CI + Holm 校正）见 `report.md` 结果节",
        "",
        "## 4. 结论与局限",
        "- 结论、不确定性、后续实验建议见 `report.md` 讨论节",
        "",
        "## 5. 复现路径",
        "- 一键复现见 `RUNBOOK.md`；证据链与产物清单见 `manifest.json`",
    ])


def render_runbook(name: str, state: dict[str, Any], *, timings: dict[str, Any] | None = None) -> str:
    meta = state.get("meta") or {}
    timings = timings or {}
    return f"""# RUNBOOK：复现「{meta.get('title', name)}」

> 复现包：`{name}`　生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}

## 硬件与系统要求
- 建议：4 核 CPU / 8GB 内存（本案例为 CPU 实验，无需 GPU）
- 实测本机：{platform.platform()}（{platform.machine()}）

## 环境重建
1. Python 3.12+（建议独立 venv）
2. 安装依赖：`pip install -r environment/requirements-lock.txt`（国内建议清华镜像 `-i https://pypi.tuna.tsinghua.edu.cn/simple`）
3. 全链路复现需配置 `.env` 的书生 API Key（`INTERN_API_KEY`）；仅实验层复现不需要 Key。

## 复现步骤

### 方式 A：实验层最小复现（无需 API Key，推荐验收用）
```bash
python scripts/run_dsl.py --dsl experiment/dsl.json --timesteps 600 --seeds 0,1 --out data/runs
```
- 预期：全部 run 成功；在 `data/runs/<exp_id>/summary.json` 看到 n_success = 臂数×种子数
- 实测耗时参考：{timings.get('run_dsl_demo', '33 runs × 8000 步 ≈ 363 秒（本机）')}

### 方式 B：全链路复现（含检索/精读/写作，需 API Key）
```bash
python scripts/try_agents_e2e.py --only 1 --timesteps 600 --seeds 0,1
```
- 预期：phase=completed，产物落盘 `data/agent_runs/`

## 产物校验
- `report.md`：技术报告（关键结论均带 [证据ID] 引用）
- `experiment/dsl.json`：实验方案（可被 `run_dsl.py` 直接消费）
- `runs/`：原始指标与曲线（metrics.json / curves.csv）
- `manifest.json`：全部文件的 sha256 清单

## 已知限制
- docker 镜像 digest 见 `environment/docker_note.md`（镜像化执行在 T17 集成）
- 演示配置步数较小（600 步），统计结论的严谨性限制已在报告讨论节声明
"""


def export_repro_bundle(
    state: dict[str, Any],
    *,
    out_root: str | Path,
    repo_root: str | Path = ".",
    name: str | None = None,
    runs_root: str | Path | None = None,
    figures: list[dict[str, str]] | None = None,
    timings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """导出复现包；返回 {bundle_dir, manifest_path, n_files, files}。"""
    repo = Path(repo_root)
    meta = state.get("meta") or {}
    slug = name or f"{meta.get('thread_id', 'research')}-bundle"
    bundle = Path(out_root) / slug
    if bundle.exists():
        shutil.rmtree(bundle)
    (bundle / "figures").mkdir(parents=True)
    (bundle / "experiment").mkdir()
    (bundle / "environment").mkdir()
    (bundle / "runs").mkdir()

    # 1) 报告与配套材料
    report_md = ((state.get("report") or {}).get("markdown") or "（无报告）")
    (bundle / "report.md").write_text(report_md, encoding="utf-8")
    (bundle / "report_executive_summary.md").write_text(
        render_executive_summary(state), encoding="utf-8"
    )
    fig_list = figures or []
    (bundle / "report_ppt_outline.md").write_text(
        render_ppt_outline(state, fig_list), encoding="utf-8"
    )
    for fig in fig_list:
        src = Path(fig["path"])
        if src.exists():
            shutil.copy2(src, bundle / "figures" / src.name)

    # 2) 实验 DSL
    plan = state.get("plan") or {}
    (bundle / "experiment" / "dsl.json").write_text(
        plan.get("dsl_json") or "{}", encoding="utf-8"
    )

    # 2b) 证据索引（evidence store ↔ report 双向链接：id → 来源定位 + 是否被报告引用）
    evidences = state.get("evidences") or []
    if evidences:
        index = []
        for e in evidences:
            e = e if isinstance(e, dict) else getattr(e, "model_dump", lambda: {})()
            eid = str(e.get("id", ""))
            index.append({
                "evidence_id": eid,
                "paper_id": e.get("paper_id", ""),
                "page": e.get("page"),
                "kind": e.get("kind", ""),
                "claim": e.get("claim", ""),
                "anchor_verified": bool(e.get("anchor_verified", False)),
                "cited_in_report": bool(eid and eid in report_md),
            })
        (bundle / "evidence_index.json").write_text(
            json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # 3) 原始运行数据（metrics/curves/summary）
    runs_root = Path(runs_root) if runs_root else repo / "data" / "runs"
    exp_id = plan.get("id", "")
    n_run_files = 0
    if exp_id and (runs_root / exp_id).exists():
        for pattern in ("**/metrics.json", "**/curves.csv", "summary.json", "summary.md"):
            for src in (runs_root / exp_id).glob(pattern):
                dst = bundle / "runs" / src.relative_to(runs_root / exp_id)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                n_run_files += 1

    # 4) 环境锁与代码快照
    env = _env_lock(repo)
    (bundle / "environment" / "requirements-lock.txt").write_text(
        env["pip_freeze"] + "\n", encoding="utf-8"
    )
    (bundle / "environment" / "runtime.json").write_text(
        json.dumps({k: v for k, v in env.items() if k != "pip_freeze"}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (bundle / "environment" / "docker_note.md").write_text(
        "# Docker 镜像说明\n\n实验执行镜像化（digest 固定）在 T17 集成；当前复现为本地 venv 直跑。\n",
        encoding="utf-8",
    )
    (bundle / "environment" / "code_snapshot.json").write_text(
        json.dumps(_git_snapshot(repo), ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 5) RUNBOOK
    (bundle / "RUNBOOK.md").write_text(
        render_runbook(slug, state, timings=timings), encoding="utf-8"
    )

    # 6) manifest（sha256 清单）
    files = sorted(p for p in bundle.rglob("*") if p.is_file())
    manifest = {
        "name": slug,
        "created": datetime.now().isoformat(timespec="seconds"),
        "n_files": len(files),
        "n_run_files": n_run_files,
        "files": [
            {"path": str(p.relative_to(bundle)), "sha256": _sha256(p), "bytes": p.stat().st_size}
            for p in files
        ],
    }
    manifest_path = bundle / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "bundle_dir": str(bundle),
        "manifest_path": str(manifest_path),
        "n_files": len(files) + 1,
        "files": [f["path"] for f in manifest["files"]],
    }