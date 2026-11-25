"""统计分析引擎（T11）：描述统计、参数/非参检验、效应量、bootstrap CI、多重比较校正。

零 LLM 依赖（确定性），供统计师 agent、严谨性检查器与报告生成消费。
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import stats as sps


def _arr(values: list[float]) -> np.ndarray:
    return np.asarray([v for v in values if v is not None], dtype=float)


def describe(values: list[float]) -> dict[str, float]:
    """描述统计：n/mean/std(ddof=1)/median/iqr/min/max。"""
    arr = _arr(values)
    if arr.size == 0:
        return {}
    out = {
        "n": float(arr.size),
        "mean": float(np.mean(arr)),
        "std": float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0,
        "median": float(np.median(arr)),
        "iqr": float(np.percentile(arr, 75) - np.percentile(arr, 25)),
        "min": float(arr.min()),
        "max": float(arr.max()),
    }
    return {k: round(v, 6) for k, v in out.items()}


def mann_whitney(a: list[float], b: list[float]) -> dict[str, Any]:
    aa, bb = _arr(a), _arr(b)
    if aa.size < 2 or bb.size < 2:
        return {"ok": False, "reason": "样本量不足（每臂需 ≥2）"}
    u, p = sps.mannwhitneyu(aa, bb, alternative="two-sided")
    return {"ok": True, "statistic": float(u), "p_value": float(p), "test": "mannwhitneyu"}


def t_test(a: list[float], b: list[float], *, paired: bool = False) -> dict[str, Any]:
    aa, bb = _arr(a), _arr(b)
    if paired and aa.size == bb.size and aa.size >= 2:
        t, p = sps.ttest_rel(aa, bb)
        return {"ok": True, "statistic": float(t), "p_value": float(p), "test": "ttest_rel"}
    if aa.size < 2 or bb.size < 2:
        return {"ok": False, "reason": "样本量不足"}
    t, p = sps.ttest_ind(aa, bb, equal_var=False)
    return {"ok": True, "statistic": float(t), "p_value": float(p), "test": "ttest_ind_welch"}


def cohens_d(a: list[float], b: list[float]) -> dict[str, Any]:
    """标准 Cohen's d（pooled sd），正值表示 b 均值更高。"""
    aa, bb = _arr(a), _arr(b)
    if aa.size < 2 or bb.size < 2:
        return {"ok": False, "reason": "样本量不足"}
    ma, mb = float(np.mean(aa)), float(np.mean(bb))
    va, vb = float(np.var(aa, ddof=1)), float(np.var(bb, ddof=1))
    pooled = ((va * (aa.size - 1) + vb * (bb.size - 1)) / (aa.size + bb.size - 2)) ** 0.5
    if pooled == 0:
        return {"ok": False, "reason": "组内方差为 0"}
    return {"ok": True, "value": (mb - ma) / pooled, "control_mean": ma, "treat_mean": mb}


def cliffs_delta(a: list[float], b: list[float]) -> dict[str, Any]:
    """Cliff's delta（非参效应量，[-1,1]，正值表示 b 更大）。"""
    aa, bb = _arr(a), _arr(b)
    if aa.size == 0 or bb.size == 0:
        return {"ok": False, "reason": "样本为空"}
    greater = sum(1 for x in bb for y in aa if x > y)
    less = sum(1 for x in bb for y in aa if x < y)
    delta = (greater - less) / (aa.size * bb.size)
    return {"ok": True, "value": float(delta)}


def bootstrap_ci(
    values: list[float],
    *,
    n_boot: int = 5000,
    alpha: float = 0.05,
    seed: int = 0,
) -> dict[str, Any]:
    """均值的 bootstrap 百分位 CI。"""
    arr = _arr(values)
    if arr.size < 2:
        return {"ok": False, "reason": "样本量不足"}
    rng = np.random.default_rng(seed)
    samples = rng.choice(arr, size=(n_boot, arr.size), replace=True).mean(axis=1)
    lo, hi = np.percentile(samples, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return {"ok": True, "point": float(np.mean(arr)), "lo": float(lo), "hi": float(hi),
            "n_boot": n_boot, "alpha": alpha}


def bootstrap_diff_ci(
    a: list[float], b: list[float], *, n_boot: int = 5000, alpha: float = 0.05, seed: int = 0
) -> dict[str, Any]:
    """均值差 (b-a) 的 bootstrap CI（是否跨 0 即等价显著性判断）。"""
    aa, bb = _arr(a), _arr(b)
    if aa.size < 2 or bb.size < 2:
        return {"ok": False, "reason": "样本量不足"}
    rng = np.random.default_rng(seed)
    da = rng.choice(aa, size=(n_boot, aa.size), replace=True).mean(axis=1)
    db = rng.choice(bb, size=(n_boot, bb.size), replace=True).mean(axis=1)
    diff = db - da
    lo, hi = np.percentile(diff, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return {"ok": True, "point": float(np.mean(bb) - np.mean(aa)),
            "lo": float(lo), "hi": float(hi), "excludes_zero": bool(lo > 0 or hi < 0)}


def permutation_test(
    a: list[float], b: list[float], *, n_perm: int = 10000, seed: int = 0
) -> dict[str, Any]:
    """两样本均值差置换检验。"""
    aa, bb = _arr(a), _arr(b)
    if aa.size < 2 or bb.size < 2:
        return {"ok": False, "reason": "样本量不足"}
    rng = np.random.default_rng(seed)
    observed = abs(float(np.mean(bb) - np.mean(aa)))
    pool = np.concatenate([aa, bb])
    na = aa.size
    count = 0
    for _ in range(n_perm):
        rng.shuffle(pool)
        stat = abs(float(np.mean(pool[na:]) - np.mean(pool[:na])))
        if stat >= observed:
            count += 1
    return {"ok": True, "p_value": (count + 1) / (n_perm + 1), "n_perm": n_perm}


def normality_check(values: list[float]) -> dict[str, Any]:
    """Shapiro-Wilk 正态性检验（n>=3 时给出结论）。"""
    arr = _arr(values)
    if arr.size < 3:
        return {"ok": False, "reason": "样本量不足以检验正态性"}
    w, p = sps.shapiro(arr)
    return {"ok": True, "statistic": float(w), "p_value": float(p),
            "normal_at_0.05": bool(p >= 0.05)}


def holm_correction(p_values: dict[str, float], *, alpha: float = 0.05) -> dict[str, Any]:
    """Holm-Bonferroni 逐步校正（控制 FWER）。"""
    items = sorted(p_values.items(), key=lambda kv: kv[1])
    m = len(items)
    adjusted: dict[str, float] = {}
    prev = 0.0
    for rank, (name, p) in enumerate(items, start=1):
        adj = min(1.0, max(prev, (m - rank + 1) * p))
        adjusted[name] = adj
        prev = adj
    return {"adjusted": adjusted, "method": "holm", "alpha": alpha,
            "significant": [k for k, v in adjusted.items() if v < alpha]}


def bh_correction(p_values: dict[str, float], *, alpha: float = 0.05) -> dict[str, Any]:
    """Benjamini-Hochberg 校正（控制 FDR）。"""
    items = sorted(p_values.items(), key=lambda kv: kv[1])
    m = len(items)
    adjusted: dict[str, float] = {}
    prev = 1.0
    for rank in range(m, 0, -1):
        name, p = items[rank - 1]
        adj = min(prev, p * m / rank)
        adjusted[name] = adj
        prev = adj
    return {"adjusted": adjusted, "method": "bh", "alpha": alpha,
            "significant": [k for k, v in adjusted.items() if v < alpha]}