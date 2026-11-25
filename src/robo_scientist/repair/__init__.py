"""实验自修复闭环（T9）：错误分类 → LLM 补丁 → 重跑 / 升级 PI，全程留痕。"""

from robo_scientist.repair.classifier import (
    ErrorClass,
    classify_failure,
    classify_run_result,
    is_repairable,
)
from robo_scientist.repair.loop import RepairLoop, RepairOutcome
from robo_scientist.repair.patcher import apply_patch, env_candidates, propose_patch

__all__ = [
    "ErrorClass",
    "RepairLoop",
    "RepairOutcome",
    "apply_patch",
    "classify_failure",
    "classify_run_result",
    "env_candidates",
    "is_repairable",
    "propose_patch",
]