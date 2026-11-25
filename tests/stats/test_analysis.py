"""统计引擎测试：描述统计、检验（与 scipy 对照）、效应量、bootstrap、多重比较校正。"""

from __future__ import annotations

from robo_scientist.stats import (
    bh_correction,
    bootstrap_ci,
    bootstrap_diff_ci,
    cliffs_delta,
    cohens_d,
    describe,
    holm_correction,
    mann_whitney,
    normality_check,
    permutation_test,
    t_test,
)


def test_describe_basic():
    d = describe([1.0, 2.0, 3.0, 4.0])
    assert d["n"] == 4
    assert d["mean"] == 2.5
    assert d["median"] == 2.5
    assert d["min"] == 1.0 and d["max"] == 4.0
    assert d["std"] > 1.0  # ddof=1
    assert describe([]) == {}


def test_mann_whitney_matches_scipy():
    from scipy import stats as sps

    a, b = [1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]
    got = mann_whitney(a, b)
    _, p = sps.mannwhitneyu(a, b, alternative="two-sided")
    assert got["ok"] and got["p_value"] == p
    assert mann_whitney([1.0], [2.0])["ok"] is False


def test_t_test_and_normality():
    got = t_test([1.0, 2.0, 3.0], [4.0, 5.0, 6.0])
    assert got["ok"] and got["test"] == "ttest_ind_welch" and got["p_value"] < 0.05
    norm = normality_check([1.0, 2.0, 3.0, 4.0, 5.0, 2.5, 3.5])
    assert norm["ok"] and "normal_at_0.05" in norm
    assert normality_check([1.0, 2.0])["ok"] is False


def test_effect_sizes():
    d = cohens_d([1.0, 2.0, 3.0], [4.0, 5.0, 6.0])
    assert d["ok"] and d["value"] > 0  # 处理组更高
    cd = cliffs_delta([1.0, 2.0], [3.0, 4.0])
    assert cd["ok"] and cd["value"] == 1.0  # 完全分离
    assert cohens_d([1.0], [2.0])["ok"] is False


def test_bootstrap_ci_and_diff():
    ci = bootstrap_ci([10.0, 11.0, 12.0, 13.0, 14.0], n_boot=2000)
    assert ci["ok"] and ci["lo"] < ci["point"] < ci["hi"]
    diff = bootstrap_diff_ci([1.0, 2.0, 3.0, 4.0], [10.0, 11.0, 12.0, 13.0], n_boot=2000)
    assert diff["ok"] and diff["excludes_zero"] and diff["point"] > 0


def test_permutation_test_detects_shift():
    p = permutation_test([0.1, 0.2, 0.3, 0.4], [9.0, 9.1, 9.2, 9.3], n_perm=2000)
    assert p["ok"] and p["p_value"] < 0.1
    same = permutation_test([1.0, 2.0, 3.0], [1.0, 2.0, 3.0], n_perm=2000)
    assert same["p_value"] > 0.3


def test_corrections_known_example():
    # Holm 已知示例：p=[0.01,0.02,0.03,0.04] → 调整后 [0.04,0.06,0.06,0.06]
    holm = holm_correction({"a": 0.01, "b": 0.02, "c": 0.03, "d": 0.04})
    adj = holm["adjusted"]
    assert adj["a"] == 0.04
    assert all(v <= 0.07001 for v in adj.values())
    assert holm["significant"] == ["a"]
    bh = bh_correction({"a": 0.01, "b": 0.02, "c": 0.03, "d": 0.04})
    assert bh["adjusted"]["d"] == 0.04  # BH: 0.04*4/4
    assert bh["method"] == "bh"