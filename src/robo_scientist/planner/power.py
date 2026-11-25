"""统计功效 → 每臂最少重复数（零依赖闭式近似，供 DSL 静态预检引用）。

两独立等组、双侧检验、标准化效应量 Cohen's d：
    n_per_group = 2 * ((z_{1-α/2} + z_{1-β}) / d)^2
例：d=0.8, α=0.05, power=0.8 → n≈25（G*Power 用 t 分布迭代给 26，同量级）。
"""

from __future__ import annotations

import math
from statistics import NormalDist

from robo_scientist.planner.schemas import PowerConfig

_MIN_REPEATS = 3
_Z = NormalDist().inv_cdf


def suggested_repeats(
    min_effect_size: float,
    alpha: float = 0.05,
    power: float = 0.8,
) -> int:
    """每臂建议重复数（向上取整，下限 3）。参数非法时抛 ValueError。"""
    if min_effect_size <= 0:
        raise ValueError("min_effect_size 必须为正数")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha 必须在 (0,1) 内")
    if not 0.0 < power < 1.0:
        raise ValueError("power 必须在 (0,1) 内")
    n = 2 * ((_Z(1 - alpha / 2) + _Z(power)) / min_effect_size) ** 2
    return max(_MIN_REPEATS, math.ceil(n))


def fill_suggested_repeats(cfg: PowerConfig) -> PowerConfig:
    """用功效公式回填 suggested_repeats（校验通过后调用）。"""
    return cfg.model_copy(
        update={"suggested_repeats": suggested_repeats(cfg.min_effect_size, cfg.alpha, cfg.power)}
    )
