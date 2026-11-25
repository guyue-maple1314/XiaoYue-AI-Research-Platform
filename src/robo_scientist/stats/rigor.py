"""严谨性检查器（T11 / TR-11.1）：种子数/功效、效应量与 CI 完备性、多重比较、选择性报告。

不达标时自动生成「补实验请求」（可操作指令），供 PI 三选一裁决消费。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Severity = Literal["blocking", "major", "minor"]


@dataclass(frozen=True)
class RigorFlag:
    code: str
    severity: Severity
    message: str
    recommendation: str


@dataclass
class RigorReport:
    flags: list[RigorFlag] = field(default_factory=list)
    supplementary_requests: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.flags

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "flags": [
                {"code": f.code, "severity": f.severity, "message": f.message,
                 "recommendation": f.recommendation}
                for f in self.flags
            ],
            "supplementary_requests": self.supplementary_requests,
        }


def check_rigor(
    *,
    n_seeds: int,
    suggested_repeats: int,
    n_comparisons: int = 1,
    corrected: bool = False,
    has_effect_size: bool = False,
    has_ci: bool = False,
    metrics_reported: int = 0,
    metrics_total: int = 0,
    failed_runs: int = 0,
    total_runs: int = 0,
    distribution_checked: bool = False,
) -> RigorReport:
    """对一次分析结果做严谨性体检；完整达标的结果集不产生任何 flag（TR-11.1 不误报）。

    参数：
    - n_seeds：每臂实际种子数（取最小臂）；suggested_repeats：功效公式建议值
    - n_comparisons/corrected：多重比较数量与是否已校正
    - has_effect_size/has_ci：是否报告效应量与置信区间
    - metrics_reported/metrics_total：选择性报告检查（报出 < 总量 时提示）
    - failed_runs/total_runs：运行失败率
    - distribution_checked：是否做了分布假设检查（非参检验可豁免）
    """
    report = RigorReport()
    flags = report.flags
    requests = report.supplementary_requests

    if n_seeds < suggested_repeats:
        sev: Severity = "blocking" if n_seeds < 3 else "major"
        flags.append(RigorFlag(
            "R01", sev,
            f"每臂种子数 {n_seeds} < 功效建议 {suggested_repeats}（该样本量检测不到声明效应量）",
            f"将每臂种子数提升至 ≥{suggested_repeats} 后重跑全部实验臂",
        ))
        requests.append(
            f"补实验：每臂种子数从 {n_seeds} 提升到 ≥{suggested_repeats}（保持单臂改动的控制变量不变）"
        )
    if not has_effect_size:
        flags.append(RigorFlag(
            "R02", "major", "未报告效应量（无法判断效应大小与实用显著性）",
            "补充 Cohen's d / Cliff's delta（非参）及其置信区间",
        ))
        requests.append("补充效应量计算与报告（Cohen's d 或 Cliff's delta + bootstrap CI）")
    if not has_ci:
        flags.append(RigorFlag(
            "R03", "major", "未报告置信区间（不确定性表述缺失）",
            "补充 bootstrap 95% CI（组均值与组间差值）",
        ))
        requests.append("补充 bootstrap 95% 置信区间（均值与差值）")
    if n_comparisons > 1 and not corrected:
        flags.append(RigorFlag(
            "R04", "major", f"{n_comparisons} 次比较未做多重比较校正（假阳性膨胀）",
            "应用 Holm-Bonferroni（FWER）或 BH（FDR）校正",
        ))
        requests.append("对多重比较应用 Holm-Bonferroni 校正后重新判定显著性")
    if metrics_total > 0 and metrics_reported < metrics_total:
        flags.append(RigorFlag(
            "R05", "minor",
            f"仅报告 {metrics_reported}/{metrics_total} 个指标（存在选择性报告风险）",
            "报告全部预注册指标，或说明未报告指标的理由",
        ))
    if total_runs > 0 and failed_runs > 0:
        ratio = failed_runs / total_runs
        sev2: Severity = "major" if ratio > 0.2 else "minor"
        flags.append(RigorFlag(
            "R06", sev2, f"{failed_runs}/{total_runs} 次运行失败（失败数据可能引入偏差）",
            "在报告中说明失败原因与处置（重跑/剔除），失败率 >20% 需修复后重跑",
        ))
        if ratio > 0.2:
            requests.append(f"修复失败原因后重跑（当前失败率 {ratio:.0%}）")
    if not distribution_checked:
        flags.append(RigorFlag(
            "R07", "minor", "未做分布假设检查",
            "对参数检验先做正态性检验（Shapiro-Wilk）；或改用非参检验并说明",
        ))
    if not flags:
        report.supplementary_requests = []
    return report