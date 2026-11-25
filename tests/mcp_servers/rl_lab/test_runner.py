"""训练引擎测试：参数映射、阈值/曲线工具、真实小训练产物 schema。"""

from __future__ import annotations

from pathlib import Path

from mcp_servers.rl_lab.runner import (
    resolve_sb3_kwargs,
    steps_to_threshold,
    threshold_for,
    train_and_eval,
)
from mcp_servers.rl_lab.schemas import RunSpec


def _spec(**overrides) -> RunSpec:
    base = dict(
        exp_id="T",
        arm_name="a",
        arm_role="control",
        seed=0,
        env_id="CartPole-v1",
        algorithm="PPO",
        parameters={"n_steps": 128, "batch_size": 64},
        total_timesteps=600,
        eval_episodes=4,
    )
    return RunSpec(**{**base, **overrides})


def test_resolve_sb3_kwargs_aliases_and_ignored():
    spec = _spec(parameters={
        "clip_eps": 0.2, "clip_vf_loss": 0.1, "entropy_coef": 0.01,
        "learning_rate": 3e-4, "kl_coef": 0.0, "network_architecture": "64x64",
    })
    kwargs, ignored = resolve_sb3_kwargs(spec)
    assert kwargs["clip_range"] == 0.2
    assert kwargs["clip_range_vf"] == 0.1
    assert kwargs["ent_coef"] == 0.01
    assert kwargs["learning_rate"] == 3e-4
    assert "kl_coef" in ignored and "network_architecture" in ignored


def test_dqn_param_aliases():
    spec = _spec(algorithm="DQN", parameters={"replay_buffer_capacity": 10_000, "batch_size": 32})
    kwargs, ignored = resolve_sb3_kwargs(spec)
    assert kwargs["buffer_size"] == 10_000
    assert kwargs["batch_size"] == 32
    assert ignored == []


def test_threshold_for_envs():
    assert threshold_for("CartPole-v1") == 475.0
    assert threshold_for("MiniGrid-DoorKey-5x5-v0") == 0.5
    assert threshold_for("SomeUnknown-v0") is None


def test_steps_to_threshold_windowed():
    episodes = [(i * 100, i, float(v), 50) for i, v in enumerate([0, 0, 0, 0, 0] + [200] * 20)]
    got = steps_to_threshold(episodes, threshold=100.0, window=5)
    assert got == 700  # 首个滑动均值达标（[0,0,200,200,200]@i=7）的 timesteps
    assert steps_to_threshold(episodes, threshold=None) is None
    assert steps_to_threshold(episodes, threshold=999.0) is None


async def test_train_smoke_and_artifacts(tmp_path: Path):
    res = train_and_eval(_spec(), tmp_path)
    assert res.status == "success", res.error
    names = {"config.json", "metrics.json", "curves.csv", "figure.png", "logs.txt", "model.zip"}
    assert names <= set(res.artifacts)
    for path in res.artifacts.values():
        assert Path(path).exists()
    assert res.metrics.mean_return is not None
    assert res.metrics.episode_length_mean is not None
    assert res.n_train_episodes > 0
    cfg = (tmp_path / "T" / "a" / "seed0" / "config.json").read_text(encoding="utf-8")
    assert "n_steps" in cfg


async def test_minigrid_shaping_train_smoke(tmp_path: Path):
    spec = _spec(
        env_id="MiniGrid-DoorKey-5x5-v0",
        parameters={"n_steps": 128, "batch_size": 64, "reward_variant": "shaping", "shaping_coef": 0.05},
        total_timesteps=512,
        eval_episodes=3,
    )
    res = train_and_eval(spec, tmp_path)
    assert res.status == "success", res.error
    assert res.metrics.mean_return is not None
    assert Path(res.artifacts["curves.csv"]).exists()


async def test_failed_run_reports_structured_error(tmp_path: Path):
    spec = _spec(env_id="NotARealEnv-v9", total_timesteps=100)
    res = train_and_eval(spec, tmp_path)
    assert res.status == "failed"
    assert res.error  # 结构化错误供 T9 自修复闭环消费
    assert Path(res.artifacts["logs.txt"]).exists()