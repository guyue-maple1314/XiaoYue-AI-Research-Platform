"""严谨性检查器测试（TR-11.1）：缺陷结果集必须报出并生成补实验建议；完整结果集不误报。"""

from __future__ import annotations

from robo_scientist.stats import check_rigor


def test_defective_results_trigger_supplementary_request():
    """TR-11.1 缺陷集：5 种子、无效应量、无 CI、2 次比较未校正 → 必须报出。"""
    report = check_rigor(
        n_seeds=5,
        suggested_repeats=17,
        n_comparisons=2,
        corrected=False,
        has_effect_size=False,
        has_ci=False,
        metrics_reported=1,
        metrics_total=3,
        failed_runs=0,
        total_runs=10,
    )
    codes = {f.code for f in report.flags}
    assert not report.passed
    assert {"R01", "R02", "R03", "R04"} <= codes
    assert "R05" in codes  # 选择性报告风险（1/3 指标）
    assert report.supplementary_requests, "必须生成补实验建议"
    assert any("5" in r and "17" in r for r in report.supplementary_requests), \
        "补实验建议必须包含种子数提升（5 → ≥17）"
    r01 = next(f for f in report.flags if f.code == "R01")
    assert r01.severity == "major"  # 5 ≥ 3 但 < 建议值


def test_very_few_seeds_is_blocking():
    report = check_rigor(n_seeds=2, suggested_repeats=25, has_effect_size=True,
                         has_ci=True, corrected=True, distribution_checked=True)
    r01 = next(f for f in report.flags if f.code == "R01")
    assert r01.severity == "blocking"


def test_complete_results_no_false_positive():
    """TR-11.1 完整集：种子达标 + 效应量 + CI + 校正 + 无失败 → 零 flag。"""
    report = check_rigor(
        n_seeds=17,
        suggested_repeats=17,
        n_comparisons=2,
        corrected=True,
        has_effect_size=True,
        has_ci=True,
        metrics_reported=3,
        metrics_total=3,
        failed_runs=0,
        total_runs=34,
        distribution_checked=True,
    )
    assert report.passed
    assert report.flags == []
    assert report.supplementary_requests == []


def test_high_failure_rate_requests_rerun():
    report = check_rigor(
        n_seeds=17, suggested_repeats=17, has_effect_size=True, has_ci=True,
        corrected=True, distribution_checked=True,
        failed_runs=8, total_runs=34,
    )
    r06 = next(f for f in report.flags if f.code == "R06")
    assert r06.severity == "major"  # 23.5% > 20%
    assert any("失败" in r for r in report.supplementary_requests)


def test_report_to_dict_serializable():
    report = check_rigor(n_seeds=5, suggested_repeats=17, has_effect_size=True,
                         has_ci=True, corrected=True, distribution_checked=True)
    payload = report.to_dict()
    assert payload["passed"] is False
    assert payload["flags"][0]["code"] == "R01"
    assert isinstance(payload["supplementary_requests"], list)