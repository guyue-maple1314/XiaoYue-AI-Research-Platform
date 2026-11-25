"""出版级图表（T11）：统一主题色板与常用图型（组间对比 / 学习曲线 / 分布箱线）。

图表统一输出 PNG（dpi 150），配色与网格样式统一，供报告内嵌（T13）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# 统一主题
THEME = {
    "control": "#4C72B0",     # 对照组蓝
    "treatment": "#DD8452",   # 处理组橙
    "accent": "#55A868",
    "grid": "#D9D9D9",
    "text": "#2F2F2F",
    "threshold": "#C44E52",
}


def _plt() -> Any:  # noqa: ANN401
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "figure.dpi": 150,
        "savefig.dpi": 150,
        "axes.edgecolor": THEME["text"],
        "axes.labelcolor": THEME["text"],
        "text.color": THEME["text"],
        "axes.grid": True,
        "grid.color": THEME["grid"],
        "grid.linewidth": 0.6,
        "axes.axisbelow": True,
        "font.size": 10,
    })
    return plt


def grouped_bar_with_ci(
    arm_stats: list[dict[str, Any]],
    metric: str,
    out_path: str | Path,
    *,
    title: str = "",
    y_label: str = "",
) -> str:
    """组间均值柱状图（含误差线；arm_stats 元素需含 name/role/mean/std）。"""
    plt = _plt()
    names = [a["name"] for a in arm_stats]
    means = [a["mean"] for a in arm_stats]
    errs = [a.get("std", 0.0) for a in arm_stats]
    colors = [THEME["control"] if a.get("role") == "control" else THEME["treatment"]
              for a in arm_stats]
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    ax.bar(names, means, yerr=errs, capsize=4, color=colors, edgecolor="white", width=0.6)
    ax.set_title(title or f"{metric} by arm")
    ax.set_ylabel(y_label or metric)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return str(out_path)


def learning_curves(
    curves: dict[str, list[tuple[int, float]]],
    out_path: str | Path,
    *,
    title: str = "",
    threshold: float | None = None,
) -> str:
    """多臂学习曲线（均值±1σ 带；输入 {arm: [(timesteps, return), ...]} 的种子平均曲线）。"""
    plt = _plt()
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    palette = [THEME["control"], THEME["treatment"], THEME["accent"], "#8172B3", "#937860"]
    for i, (arm, points) in enumerate(curves.items()):
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        ax.plot(xs, ys, label=arm, color=palette[i % len(palette)], linewidth=1.8)
    if threshold is not None:
        ax.axhline(threshold, color=THEME["threshold"], linestyle="--", linewidth=1.0,
                   label="threshold")
    ax.set_xlabel("timesteps")
    ax.set_ylabel("episode return")
    ax.set_title(title or "learning curves")
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return str(out_path)


def boxplot_by_arm(
    values_by_arm: dict[str, list[float]],
    out_path: str | Path,
    *,
    title: str = "",
    y_label: str = "",
) -> str:
    """按臂分组的箱线图（展示分布与离群点）。"""
    plt = _plt()
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    arms = list(values_by_arm)
    ax.boxplot([values_by_arm[a] for a in arms], tick_labels=arms, patch_artist=True,
               boxprops={"facecolor": "#C7D6EE", "edgecolor": THEME["text"]},
               medianprops={"color": THEME["treatment"], "linewidth": 1.6})
    ax.set_title(title or "distribution by arm")
    ax.set_ylabel(y_label or "")
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return str(out_path)