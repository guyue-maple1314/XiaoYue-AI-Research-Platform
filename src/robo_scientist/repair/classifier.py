"""实验失败错误分类器（TR-9.1）：环境/依赖类、参数/代码类、方案不可行类。

分类决定修复路径：前两类进入代码修复 agent 循环；方案类升级 PI 重规划；
无法归类时不冒险瞎修，同样升级（保守优先）。
"""

from __future__ import annotations

import re
from enum import StrEnum

from mcp_servers.rl_lab.schemas import RunResult


class ErrorClass(StrEnum):
    ENV_DEPENDENCY = "env_dependency"  # env_id 不存在 / 缺依赖包
    PARAMETER_CODE = "parameter_code"  # 参数类型/取值非法、算法不支持
    PLAN_INFEASIBLE = "plan_infeasible"  # 方案语义冲突（变体不支持该环境等）
    UNKNOWN = "unknown"  # 无法归类（保守升级，不盲目修复）


# 按优先级从上到下匹配（先判方案语义冲突，再环境，再参数/代码）
_PATTERNS: list[tuple[ErrorClass, re.Pattern[str]]] = [
    (
        ErrorClass.PLAN_INFEASIBLE,
        re.compile(r"仅支持 MiniGrid|未知奖励变体|未能在环境中定位目标格"),
    ),
    (
        ErrorClass.ENV_DEPENDENCY,
        re.compile(r"NameNotFound|doesn't exist|ModuleNotFoundError|ImportError|No module named"),
    ),
    (
        ErrorClass.PARAMETER_CODE,
        re.compile(r"TypeError|ValueError|KeyError|AttributeError|不支持的算法|invalid|must be"),
    ),
]


def classify_failure(error: str) -> ErrorClass:
    """按错误文本分类；空或无法匹配 → UNKNOWN。"""
    text = (error or "").strip()
    if not text:
        return ErrorClass.UNKNOWN
    for klass, pattern in _PATTERNS:
        if pattern.search(text):
            return klass
    return ErrorClass.UNKNOWN


def classify_run_result(result: RunResult) -> ErrorClass:
    return classify_failure(result.error)


def is_repairable(klass: ErrorClass) -> bool:
    """前两类可进入代码修复循环；方案类与未知类升级。"""
    return klass in (ErrorClass.ENV_DEPENDENCY, ErrorClass.PARAMETER_CODE)