"""实验模板库（FR-16）：奖励 shaping / 内在奖励 / 探索策略 / 超参敏感性 / 课程学习。

模板是可组合的参数片段（非从零写代码）：agent 把模板参数并入实验臂即可使用；
runner 侧对 reward_variant/shaping_coef/intrinsic_coef 等键有原生支持。
"""

from __future__ import annotations

from typing import Any

TEMPLATES: list[dict[str, Any]] = [
    {
        "name": "potential-shaping",
        "category": "reward",
        "summary": "势函数奖励塑形（Ng et al. 1999）：不改变最优策略的前提下加速稀疏奖励任务",
        "applies_to": ["MiniGrid-*"],
        "parameters": {"reward_variant": "shaping", "shaping_coef": 0.05},
        "notes": "Φ(s) = -coef·曼哈顿距离(agent, goal)，F = γ·Φ(s') - Φ(s)；coef 建议 0.01-0.1",
        "reference": "Ng, Harada & Russell 1999, Policy invariance under reward transformations (ICML)",
    },
    {
        "name": "count-intrinsic",
        "category": "reward",
        "summary": "计数内在奖励：bonus = coef/sqrt(N(s))，缓解稀疏奖励探索难题",
        "applies_to": ["MiniGrid-*"],
        "parameters": {"reward_variant": "intrinsic", "intrinsic_coef": 0.01},
        "notes": "状态键=(agent_pos, dir, carrying)；coef 过大将淹没任务奖励，建议 0.001-0.05",
        "reference": "Bellemare et al. 2016, Unifying count-based exploration (NIPS)",
    },
    {
        "name": "sparsify",
        "category": "reward",
        "summary": "奖励稀疏化：非终止步奖励归零，用于稀疏 vs 密集奖励的样本效率研究",
        "applies_to": ["CartPole-*", "LunarLander-*", "MiniGrid-*"],
        "parameters": {"reward_variant": "sparse"},
        "notes": "对 CartPole 类密集奖励环境会显著削弱信号（这本身是研究变量）",
        "reference": "Singh et al. 2009, Where do rewards come from?",
    },
    {
        "name": "entropy-exploration",
        "category": "exploration",
        "summary": "熵奖励调节：探索强度（PPO/A2C 的 ent_coef）敏感性实验",
        "applies_to": ["CartPole-*", "MountainCar-*", "MiniGrid-*"],
        "parameters": {"entropy_coef": 0.01},
        "notes": "扫描建议 [0.0, 0.001, 0.01, 0.05]；过高导致策略过度随机、回报方差增大",
        "reference": "Mnih et al. 2016, A3C (entropy regularization)",
    },
    {
        "name": "epsilon-greedy-schedule",
        "category": "exploration",
        "summary": "DQN ε-贪心探索调度：探索率衰减速度对早期样本效率的影响",
        "applies_to": ["CartPole-*", "LunarLander-*"],
        "parameters": {"exploration_fraction": 0.1, "exploration_final_eps": 0.02},
        "notes": "exploration_fraction 扫描建议 [0.05, 0.1, 0.3]",
        "reference": "Mnih et al. 2015, Human-level control through deep RL (Nature)",
    },
    {
        "name": "replay-capacity",
        "category": "memory",
        "summary": "DQN 经验回放库容量：样本相关性与遗忘-稳定性的权衡",
        "applies_to": ["CartPole-*", "LunarLander-*"],
        "parameters": {"replay_buffer_capacity": 100_000},
        "notes": "扫描建议 [1e4, 1e5, 1e6]；小库强化样本相关性，大库拖慢早期学习",
        "reference": "Mnih et al. 2015; Zhang & Sutton 2017 (replay ratio)",
    },
    {
        "name": "clip-sweep",
        "category": "hyperparameter",
        "summary": "PPO 裁剪系数扫描：稳定性与性能的最优区间检验",
        "applies_to": ["CartPole-*", "LunarLander-*", "MiniGrid-*"],
        "parameters": {"clip_eps": 0.2},
        "notes": "扫描建议 [0.1, 0.2, 0.3]；0.2 为 Schulman 2017 默认值",
        "reference": "Schulman et al. 2017, Proximal Policy Optimization (arXiv:1707.06347)",
    },
    {
        "name": "learning-rate-sweep",
        "category": "hyperparameter",
        "summary": "学习率敏感性：RL 中最高敏感度的超参之一",
        "applies_to": ["CartPole-*", "MountainCar-*", "MiniGrid-*"],
        "parameters": {"learning_rate": 3e-4},
        "notes": "对数扫描建议 [1e-4, 3e-4, 1e-3]；过大震荡、过小收敛慢",
        "reference": "Henderson et al. 2018, Deep RL that matters (AAAI)",
    },
    {
        "name": "door-key-progression",
        "category": "curriculum",
        "summary": "课程学习：DoorKey 尺寸 5x5 → 6x6 → 8x8 分阶段训练（由易到难）",
        "applies_to": ["MiniGrid-DoorKey-*"],
        "parameters": {"curriculum_stages": ["MiniGrid-DoorKey-5x5-v0", "MiniGrid-DoorKey-6x6-v0", "MiniGrid-DoorKey-8x8-v0"]},
        "notes": "当前 runner 单阶段执行；多阶段课程由实验臂逐段设置 env_id 实现（T11 增强为一键）；"
                 "Bengio et al. 2009 讨论了课程效应方向的不确定性",
        "reference": "Bengio et al. 2009, Curriculum learning (ICML)",
    },
]


def list_templates(category: str = "") -> list[dict[str, Any]]:
    if category:
        return [t for t in TEMPLATES if t["category"] == category]
    return list(TEMPLATES)


def get_template(name: str) -> dict[str, Any] | None:
    return next((t for t in TEMPLATES if t["name"] == name), None)