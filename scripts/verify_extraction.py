"""TR-6.1 图表抽数核验：模型抽数结果 vs 人工真值，输出范围归一化误差统计表。

用法：
    python scripts/verify_extraction.py <名称...>   # 如 resnet_fig1_p1 dqn_fig3
    python scripts/verify_extraction.py             # 无参数 = 核验 truth/ 下全部真值

误差定义：|pred - true| / (y 轴刻度跨度) × 100%。
判定：总体中位数 ≤ 15% 为 PASS。
fabrication（模型点落在真值定义域外）与 miss（真值 x 超出模型 x 跨度）单列计数，不计入中位数。
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FIG_DIR = ROOT / "data" / "figures"
TRUTH_DIR = DATA_FIG_DIR / "truth"
PASS_THRESHOLD = 15.0
EPS = 1e-9


def _interp_y(points: list[tuple[float, float]], x: float) -> float:
    """在按 x 升序的模型点列上线性插值（越界时取端点值）。"""
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):  # noqa: B905 — points[1:] 天然短一元素
        if x0 <= x <= x1:
            if x1 - x0 < EPS:
                return y1
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def _match_series(truth_series: dict, model_series: list[dict], used: set[int]) -> dict | None:
    """按 match_keywords 对模型 series 名称打分匹配；每个模型 series 只匹配一次。

    无 keywords（单序列真值）时优先名称包含，其次回退到"模型仅一条序列"。
    """
    keywords = [str(k).lower() for k in truth_series.get("match_keywords", []) if str(k)]
    t_name = str(truth_series.get("name", "")).lower()
    best: dict | None = None
    best_idx, best_score = -1, 0
    for i, m in enumerate(model_series):
        if i in used:
            continue
        m_name = str(m.get("name", "")).lower()
        score = sum(1 for k in keywords if k in m_name)
        if not keywords and t_name and t_name in m_name:
            score = 1
        if score > best_score:
            best, best_idx, best_score = m, i, score
    if best is None and len(model_series) == 1 and not used:
        return model_series[0]
    if best is not None:
        used.add(best_idx)
    return best


def verify_one(name: str) -> dict:
    truth_path = TRUTH_DIR / f"{name}_truth.json"
    extr_path = DATA_FIG_DIR / f"{name}_extraction.json"
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    extraction = json.loads(extr_path.read_text(encoding="utf-8"))

    y_lo, y_hi = truth["axis"]["y_range"]
    span = float(y_hi) - float(y_lo)
    model_series = extraction.get("series", [])

    print(f"\n=== {name} ===")
    print(f"来源: {truth.get('source', '')}")
    print(f"y 轴跨度: {span} | 抽数文件: {extr_path.name}")

    used: set[int] = set()
    all_pcts: list[float] = []
    total_miss = total_fab = 0
    unmatched = 0

    for ts in truth["series"]:
        pts = [[float(p[0]), float(p[1])] for p in ts["points"]]
        domain = ts.get("domain") or [min(p[0] for p in pts), max(p[0] for p in pts)]
        m = _match_series(ts, model_series, used)
        if m is None:
            unmatched += 1
            total_miss += len(pts)
            print(f"  序列 {ts['name']:<24} ✗ 未匹配到模型序列（记 {len(pts)} miss）")
            continue

        mpts = sorted((float(p["x"]), float(p["y"])) for p in m.get("points", []))
        fab = sum(1 for x, _ in mpts if x < domain[0] - EPS or x > domain[1] + EPS)
        pcts: list[float] = []
        misses = 0
        for tx, ty in pts:
            if not (mpts[0][0] - EPS <= tx <= mpts[-1][0] + EPS):
                misses += 1  # 真值点超出模型 x 跨度：无法插值，单列
                continue
            pred = _interp_y(mpts, tx)
            pcts.append(abs(pred - ty) / span * 100.0)
        med = statistics.median(pcts) if pcts else None
        mx = max(pcts) if pcts else None
        all_pcts.extend(pcts)
        total_miss += misses
        total_fab += fab
        med_s = f"{med:.1f}%" if med is not None else "-"
        max_s = f"{mx:.1f}%" if mx is not None else "-"
        print(f"  序列 {ts['name']:<24} 匹配→{str(m.get('name', ''))[:26]:<26} "
              f"n={len(pcts):<3} 中位 {med_s:>7} 最大 {max_s:>7} miss={misses} fabric={fab}")

    overall = statistics.median(all_pcts) if all_pcts else None
    ok = overall is not None and overall <= PASS_THRESHOLD
    overall_s = f"{overall:.2f}%" if overall is not None else "-"
    print(f"  总体: n={len(all_pcts)} 中位误差 {overall_s} (max {max(all_pcts):.1f}%) "
          f"miss={total_miss} fabrication={total_fab} 未匹配={unmatched}")
    print(f"  判定: {'PASS' if ok else 'FAIL'}（阈值中位 ≤{PASS_THRESHOLD:.0f}%）")
    return {"name": name, "median": overall, "pass": ok, "miss": total_miss,
            "fabrication": total_fab, "unmatched": unmatched}


def main() -> None:
    names = sys.argv[1:]
    if not names:
        names = sorted(p.name.removesuffix("_truth.json") for p in TRUTH_DIR.glob("*_truth.json"))
    if not names:
        print(f"未找到真值文件（{TRUTH_DIR}）")
        sys.exit(2)
    results = [verify_one(n) for n in names]
    n_pass = sum(1 for r in results if r["pass"])
    print(f"\n===== 汇总：{n_pass}/{len(results)} 图 PASS（TR-6.1 要求 3 张图全部中位误差 ≤15%）=====")
    for r in results:
        med_s = f"{r['median']:.2f}%" if r["median"] is not None else "-"
        print(f"  {r['name']:<20} 中位 {med_s:>8}  {'PASS' if r['pass'] else 'FAIL'}  "
              f"miss={r['miss']} fabric={r['fabrication']}")
    sys.exit(0 if n_pass == len(results) else 1)


if __name__ == "__main__":
    main()
