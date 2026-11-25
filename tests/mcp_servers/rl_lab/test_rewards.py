"""奖励变体 wrapper 测试（MiniGrid 真环境，数值级验证塑形公式）。"""

from __future__ import annotations

import gymnasium as gym
import minigrid  # noqa: F401 - 注册 MiniGrid 环境
import pytest

from mcp_servers.rl_lab.rewards import (
    CountBonus,
    PotentialShaping,
    SparseReward,
    apply_reward_variant,
)


def test_sparse_reward_zeroes_intermediate_steps():
    env = SparseReward(gym.make("CartPole-v1"))
    obs, _ = env.reset(seed=0)
    assert obs is not None
    rewards = []
    done = False
    while not done:
        _, r, terminated, truncated, _ = env.step(env.action_space.sample())
        rewards.append(r)
        done = terminated or truncated
    assert len(rewards) >= 2
    assert all(r == 0.0 for r in rewards[:-1])
    assert rewards[-1] == 1.0  # CartPole 终止步保留原始奖励
    env.close()


def test_potential_shaping_matches_ng_formula():
    raw = gym.make("MiniGrid-DoorKey-5x5-v0")
    shaped = PotentialShaping(gym.make("MiniGrid-DoorKey-5x5-v0"), coef=0.1, gamma=0.99)
    raw.reset(seed=0)
    shaped.reset(seed=0)
    phi_prev = shaped._phi()
    for action in [2, 2, 1, 2, 0, 2, 2, 1]:
        _, r_raw, t1, u1, _ = raw.step(action)
        _, r_shaped, t2, u2, _ = shaped.step(action)
        if t1 or u1:
            break
        phi_now = shaped._phi()
        assert r_shaped == pytest.approx(r_raw + 0.99 * phi_now - phi_prev)
        phi_prev = phi_now
    raw.close()
    shaped.close()


def test_count_bonus_decays_on_revisit():
    env = CountBonus(gym.make("MiniGrid-DoorKey-5x5-v0"), coef=1.0)
    env.reset(seed=0)
    bonuses = []
    for _ in range(3):
        env.step(0)  # turn left
        _, r, *_ = env.step(1)  # turn right 回到原状态
        bonuses.append(r)
    assert bonuses[0] == pytest.approx(1.0 / (2**0.5))
    assert bonuses[1] == pytest.approx(1.0 / (3**0.5))
    assert bonuses[0] > bonuses[1] > bonuses[2]  # 重复访问递减
    env.close()


def test_shaping_rejects_non_minigrid():
    with pytest.raises(ValueError, match="MiniGrid"):
        apply_reward_variant(gym.make("CartPole-v1"), "shaping")


def test_unknown_variant_raises():
    with pytest.raises(ValueError, match="未知奖励变体"):
        apply_reward_variant(gym.make("CartPole-v1"), "curiosity-x")


def test_dense_variant_passthrough():
    env = gym.make("CartPole-v1")
    assert apply_reward_variant(env, "dense") is env
    env.close()