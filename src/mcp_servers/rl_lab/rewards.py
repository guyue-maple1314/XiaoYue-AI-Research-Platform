"""奖励变体（FR-16）：稀疏化 / 势函数 shaping（Ng et al. 1999）/ 计数内在奖励（MiniGrid）。

变体在训练期生效；评估始终回到原始奖励口径（公平比较）。
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import gymnasium as gym


class SparseReward(gym.Wrapper):
    """稀疏化：非终止步奖励归零，只有 episode 结束步保留累积奖励。"""

    def step(self, action: Any):  # noqa: ANN401
        obs, reward, terminated, truncated, info = self.env.step(action)
        if not (terminated or truncated):
            reward = 0.0
        return obs, reward, terminated, truncated, info


def _goal_xy(u: Any) -> tuple[int, int]:  # noqa: ANN401
    """定位目标格：优先已知属性（goal_pos/goal_position），否则扫描网格找 Goal 对象。

    minigrid 3.x 的部分环境（如 DoorKey）不再暴露 goal_pos，扫描为通用兜底。
    """
    for attr in ("goal_pos", "goal_position"):
        pos = getattr(u, attr, None)
        if pos is not None and len(pos) >= 2:
            return int(pos[0]), int(pos[1])
    from minigrid.core.world_object import Goal

    grid = u.grid
    for i in range(grid.width):
        for j in range(grid.height):
            if isinstance(grid.get(i, j), Goal):
                return i, j
    raise ValueError("未能在环境中定位目标格（Goal）")


class PotentialShaping(gym.Wrapper):
    """势函数奖励塑形：F = γ·Φ(s') − Φ(s)，Φ(s) = −coef·曼哈顿距离(agent, goal)。

    仅支持 MiniGrid（依赖 unwrapped.agent_pos / Goal 定位）；Ng et al. 1999 保证
    势函数塑形不改变最优策略。
    """

    def __init__(self, env: gym.Env, coef: float, gamma: float = 0.99) -> None:
        super().__init__(env)
        if not hasattr(self.env.unwrapped, "agent_pos"):
            raise ValueError("PotentialShaping 仅支持 MiniGrid 环境（需要 agent_pos/goal_pos）")
        self.coef = coef
        self.gamma = gamma
        self._phi_prev = 0.0

    def _phi(self) -> float:
        u = self.env.unwrapped
        ax, ay = u.agent_pos
        gx, gy = _goal_xy(u)
        return -self.coef * (abs(int(ax) - int(gx)) + abs(int(ay) - int(gy)))

    def reset(self, **kwargs: Any):
        obs, info = self.env.reset(**kwargs)
        self._phi_prev = self._phi()
        return obs, info

    def step(self, action: Any):  # noqa: ANN401
        obs, reward, terminated, truncated, info = self.env.step(action)
        phi_now = self._phi()
        reward = reward + self.gamma * phi_now - self._phi_prev
        self._phi_prev = phi_now
        if terminated or truncated:
            self._phi_prev = self._phi()
        return obs, reward, terminated, truncated, info


class CountBonus(gym.Wrapper):
    """计数内在奖励：bonus = coef / sqrt(N(s))，状态键=(agent_pos, dir, carrying)。

    仅支持 MiniGrid；缓解稀疏奖励探索难题（样本效率/探索类研究问题）。
    """

    def __init__(self, env: gym.Env, coef: float = 0.01) -> None:
        super().__init__(env)
        if not hasattr(self.env.unwrapped, "agent_pos"):
            raise ValueError("CountBonus 仅支持 MiniGrid 环境（需要 agent_pos）")
        self.coef = coef
        self.counts: defaultdict[tuple, int] = defaultdict(int)

    def _key(self) -> tuple:
        u = self.env.unwrapped
        return (tuple(int(x) for x in u.agent_pos), int(u.agent_dir), u.carrying)

    def reset(self, **kwargs: Any):
        obs, info = self.env.reset(**kwargs)
        self.counts[self._key()] += 1
        return obs, info

    def step(self, action: Any):  # noqa: ANN401
        obs, reward, terminated, truncated, info = self.env.step(action)
        key = self._key()
        self.counts[key] += 1
        reward = reward + self.coef / math.sqrt(self.counts[key])
        return obs, reward, terminated, truncated, info


def apply_reward_variant(
    env: gym.Env,
    variant: str,
    *,
    shaping_coef: float = 0.05,
    intrinsic_coef: float = 0.01,
    gamma: float = 0.99,
) -> gym.Env:
    """按名称套用奖励变体；dense 原样返回。未知名称抛 ValueError（方案不可行类错误）。"""
    name = (variant or "dense").lower()
    if name == "dense":
        return env
    if name == "sparse":
        return SparseReward(env)
    if name == "shaping":
        return PotentialShaping(env, coef=shaping_coef, gamma=gamma)
    if name == "intrinsic":
        return CountBonus(env, coef=intrinsic_coef)
    raise ValueError(f"未知奖励变体：{variant}（可选 dense/sparse/shaping/intrinsic）")