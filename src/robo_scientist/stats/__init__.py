"""统计分析（T11）：确定性统计引擎 + 严谨性检查器 + 出版级图表。"""

from robo_scientist.stats.analysis import (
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
from robo_scientist.stats.plots import boxplot_by_arm, grouped_bar_with_ci, learning_curves
from robo_scientist.stats.rigor import RigorFlag, RigorReport, check_rigor

__all__ = [
    "RigorFlag",
    "RigorReport",
    "bh_correction",
    "bootstrap_ci",
    "bootstrap_diff_ci",
    "boxplot_by_arm",
    "check_rigor",
    "cliffs_delta",
    "cohens_d",
    "describe",
    "grouped_bar_with_ci",
    "holm_correction",
    "learning_curves",
    "mann_whitney",
    "normality_check",
    "permutation_test",
    "t_test",
]