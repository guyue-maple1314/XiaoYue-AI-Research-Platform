"""RL 训练执行引擎（FR-16）：RunSpec → 训练 → 评估 → 统一产物 schema。

产物（每个 run_dir，统一列）：
    config.json / metrics.json / curves.csv / figure.png / logs.txt / model.zip
评估始终使用原始奖励口径（变体仅训练期生效），保证跨臂可比。
"""

from __future__ import annotations

import csv
import json
import time
import traceback
from pathlib import Path
from typing import Any

import gymnasium as gym

from mcp_servers.rl_lab.rewards import apply_reward_variant
from mcp_servers.rl_lab.schemas import RunMetrics, RunResult, RunSpec

# 环境"解决"阈值（eval success 与 steps_to_threshold 判定；MiniGrid 单独处理）
SUCCESS_THRESHOLDS: dict[str, float] = {
    "CartPole-v1": 475.0,
    "CartPole-v0": 195.0,
    "LunarLander-v2": 200.0,
    "LunarLander-v3": 200.0,
    "MountainCar-v0": -150.0,
    "MountainCarContinuous-v0": 90.0,
}
MINIGRID_THRESHOLD = 0.5  # MiniGrid 回报 = 1 - 0.9·(步数/上限)，>0 即成功，0.5 表示高效成功

# DSL 参数名 → SB3 构造参数名（T7 生成的 DSL 用统一命名）
PARAM_ALIASES = {
    "clip_eps": "clip_range",
    "clip_vf_loss": "clip_range_vf",
    "entropy_coef": "ent_coef",
    "replay_buffer_capacity": "buffer_size",
}
# 每算法允许透传的构造参数（其余参数不生效，记入 ignored_parameters 留痕）
ALGO_KWARG_WHITELIST: dict[str, set[str]] = {
    "PPO": {
        "learning_rate", "n_steps", "batch_size", "n_epochs", "gamma", "gae_lambda",
        "clip_range", "clip_range_vf", "ent_coef", "vf_coef", "max_grad_norm", "target_kl",
    },
    "A2C": {
        "learning_rate", "n_steps", "gamma", "gae_lambda", "ent_coef", "vf_coef",
        "max_grad_norm", "normalize_advantage",
    },
    "DQN": {
        "learning_rate", "buffer_size", "learning_starts", "batch_size", "tau", "gamma",
        "train_freq", "gradient_steps", "target_update_interval", "exploration_fraction",
        "exploration_initial_eps", "exploration_final_eps",
    },
}
# 实验装置专用键：由本模块原生消费（不映射到 SB3）
SPECIAL_KEYS = {"reward_variant", "shaping_coef", "intrinsic_coef", "n_envs"}


class StatsSink:
    """跨子环境共享的 episode 曲线收集器：(timesteps, episode_idx, return, length)。"""

    def __init__(self) -> None:
        self.episodes: list[tuple[int, int, float, int]] = []
        self.total_steps = 0

    def add_step(self, n: int = 1) -> None:
        self.total_steps += n

    def add_episode(self, ret: float, length: int) -> None:
        self.episodes.append((self.total_steps, len(self.episodes), float(ret), int(length)))


class EpisodeStats(gym.Wrapper):
    """记录每个 episode 的回报/长度到共享 sink。"""

    def __init__(self, env: gym.Env, sink: StatsSink) -> None:
        super().__init__(env)
        self.sink = sink
        self._ret = 0.0
        self._len = 0

    def reset(self, **kwargs: Any):
        self._ret = 0.0
        self._len = 0
        return self.env.reset(**kwargs)

    def step(self, action: Any):  # noqa: ANN401
        obs, reward, terminated, truncated, info = self.env.step(action)
        self.sink.add_step()
        self._ret += float(reward)
        self._len += 1
        if terminated or truncated:
            self.sink.add_episode(self._ret, self._len)
            self._ret = 0.0
            self._len = 0
        return obs, reward, terminated, truncated, info


def threshold_for(env_id: str) -> float | None:
    if env_id.startswith("MiniGrid"):
        return MINIGRID_THRESHOLD
    for key, th in SUCCESS_THRESHOLDS.items():
        if env_id.startswith(key):
            return th
    return None


def _is_minigrid(env: gym.Env) -> bool:
    return hasattr(env.unwrapped, "agent_pos")


def _new_env(env_id: str, *, seed: int | None = None, flat: bool = True) -> gym.Env:
    if env_id.startswith("MiniGrid"):
        import minigrid  # noqa: F401 - 触发 gymnasium 环境注册
    env = gym.make(env_id)
    if flat and _is_minigrid(env):
        from minigrid.wrappers import FlatObsWrapper  # 延迟导入：仅 MiniGrid 需要

        env = FlatObsWrapper(env)
    if seed is not None:
        env.reset(seed=seed)
    return env


def _make_env_factory(spec: RunSpec, seed: int, sink: StatsSink):
    def _init() -> gym.Env:
        env = _new_env(spec.env_id, seed=seed)
        env = apply_reward_variant(
            env,
            spec.reward_variant,
            shaping_coef=float(spec.parameters.get("shaping_coef", 0.05)),
            intrinsic_coef=float(spec.parameters.get("intrinsic_coef", 0.01)),
            gamma=float(spec.parameters.get("gamma", 0.99)),
        )
        env = EpisodeStats(env, sink)
        return env

    return _init


def resolve_sb3_kwargs(spec: RunSpec) -> tuple[dict[str, Any], list[str]]:
    """DSL 参数 → SB3 构造参数；未识别参数留痕（不静默失效）。"""
    allowed = ALGO_KWARG_WHITELIST.get(spec.algorithm.upper(), set())
    kwargs: dict[str, Any] = {}
    ignored: list[str] = []
    for key, value in spec.parameters.items():
        if key in SPECIAL_KEYS:
            continue
        target = PARAM_ALIASES.get(key, key)
        if target in allowed:
            kwargs[target] = value
        else:
            ignored.append(key)
    return kwargs, ignored


def _build_model(spec: RunSpec, venv: Any) -> Any:  # noqa: ANN401
    from stable_baselines3 import A2C, DQN, PPO

    algos = {"PPO": PPO, "A2C": A2C, "DQN": DQN}
    algo_cls = algos.get(spec.algorithm.upper())
    if algo_cls is None:
        raise ValueError(f"不支持的算法：{spec.algorithm}（可选 PPO/A2C/DQN）")
    kwargs, _ = resolve_sb3_kwargs(spec)
    return algo_cls("MlpPolicy", venv, seed=spec.seed, verbose=0, **kwargs)


def evaluate(model: Any, spec: RunSpec, *, eval_seed_base: int = 10_000) -> RunMetrics:  # noqa: ANN401
    """确定性评估（原始奖励口径）：success_rate / mean_return / return_std / episode_length_mean。"""
    env = _new_env(spec.env_id)
    returns: list[float] = []
    lengths: list[int] = []
    successes: list[bool] = []
    use_success = _is_minigrid(env)
    threshold = spec.threshold if spec.threshold is not None else threshold_for(spec.env_id)
    try:
        for i in range(spec.eval_episodes):
            obs, _ = env.reset(seed=eval_seed_base + i)
            ret, length, done = 0.0, 0, False
            while not done:
                action, _ = model.predict(obs, deterministic=True)
                obs, reward, terminated, truncated, _ = env.step(action)
                ret += float(reward)
                length += 1
                done = bool(terminated or truncated)
            returns.append(ret)
            lengths.append(length)
            if use_success:
                successes.append(ret > 0)
            elif threshold is not None:
                successes.append(ret >= threshold)
    finally:
        env.close()

    mean_return = sum(returns) / len(returns) if returns else None
    std = _std(returns)
    return RunMetrics(
        success_rate=(sum(successes) / len(successes)) if successes else None,
        mean_return=mean_return,
        return_std=std,
        episode_length_mean=(sum(lengths) / len(lengths)) if lengths else None,
        steps_to_threshold=None,  # 由调用方从训练曲线补齐
    )


def _std(values: list[float]) -> float | None:
    if len(values) < 2:
        return 0.0 if values else None
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return var ** 0.5


def steps_to_threshold(
    episodes: list[tuple[int, int, float, int]], threshold: float | None, window: int = 20
) -> int | None:
    """训练曲线滑动平均（窗口 20）首次达到阈值的累计 timesteps。"""
    if threshold is None or not episodes:
        return None
    returns = [e[2] for e in episodes]
    for i in range(len(returns)):
        lo = max(0, i - window + 1)
        chunk = returns[lo : i + 1]
        if len(chunk) >= min(window, 10) and sum(chunk) / len(chunk) >= threshold:
            return int(episodes[i][0])
    return None


def _plot_curve(
    episodes: list[tuple[int, int, float, int]], spec: RunSpec, out_path: Path, threshold: float | None
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    xs = [e[0] for e in episodes]
    ys = [e[2] for e in episodes]
    fig, ax = plt.subplots(figsize=(7.5, 4.5), dpi=110)
    ax.plot(xs, ys, color="#9fb3c8", linewidth=0.8, alpha=0.7, label="episode return")
    if ys:
        window = min(20, max(1, len(ys) // 5))
        ma = [sum(ys[max(0, i - window + 1) : i + 1]) / len(ys[max(0, i - window + 1) : i + 1])
              for i in range(len(ys))]
        ax.plot(xs, ma, color="#1f6feb", linewidth=1.8, label=f"moving avg ({window})")
    if threshold is not None:
        ax.axhline(threshold, color="#d1242f", linewidth=1.0, linestyle="--", label="threshold")
    ax.set_xlabel("timesteps")
    ax.set_ylabel("episode return")
    ax.set_title(f"{spec.env_id} | {spec.algorithm} | {spec.arm_name} | seed{spec.seed}")
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)


def train_and_eval(spec: RunSpec, out_root: str | Path, *, keep_model: bool = True) -> RunResult:
    """执行单次训练 + 评估，落盘统一产物；失败不抛出（status=failed + error 摘要）。"""
    run_dir = Path(out_root) / spec.exp_id / spec.arm_name / f"seed{spec.seed}"
    run_dir.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, str] = {}
    started = time.time()
    _, ignored = resolve_sb3_kwargs(spec)
    venv = None
    try:
        from stable_baselines3.common.vec_env import DummyVecEnv

        sink = StatsSink()
        n_envs = max(1, int(spec.n_envs))
        venv = DummyVecEnv([_make_env_factory(spec, spec.seed + i, sink) for i in range(n_envs)])
        model = _build_model(spec, venv)
        model.learn(total_timesteps=spec.total_timesteps)

        episodes = sink.episodes
        threshold = spec.threshold if spec.threshold is not None else threshold_for(spec.env_id)

        # ---- 训练曲线产物 ----
        curves_path = run_dir / "curves.csv"
        with curves_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["timesteps", "episode", "return", "length"])
            writer.writerows(episodes)
        artifacts["curves.csv"] = str(curves_path)
        fig_path = run_dir / "figure.png"
        _plot_curve(episodes, spec, fig_path, threshold)
        artifacts["figure.png"] = str(fig_path)

        # ---- 评估（原始奖励口径）----
        metrics = evaluate(model, spec)
        metrics = metrics.model_copy(
            update={"steps_to_threshold": steps_to_threshold(episodes, threshold)}
        )
        metrics_path = run_dir / "metrics.json"
        metrics_path.write_text(metrics.model_dump_json(indent=2), encoding="utf-8")
        artifacts["metrics.json"] = str(metrics_path)

        if keep_model:
            model_path = run_dir / "model.zip"
            model.save(model_path)
            artifacts["model.zip"] = str(model_path)

        config_path = run_dir / "config.json"
        sb3_kwargs, _ = resolve_sb3_kwargs(spec)
        config_path.write_text(
            json.dumps(
                {"spec": spec.model_dump(), "sb3_kwargs": sb3_kwargs, "ignored_parameters": ignored},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        artifacts["config.json"] = str(config_path)

        logs_path = run_dir / "logs.txt"
        logs_path.write_text(
            f"status=success\nwallclock_sec={time.time() - started:.1f}\n"
            f"n_train_episodes={len(episodes)}\ntimesteps={sink.total_steps}\n"
            f"threshold={threshold}\nignored_parameters={ignored}\n",
            encoding="utf-8",
        )
        artifacts["logs.txt"] = str(logs_path)

        return RunResult(
            spec=spec,
            status="success",
            metrics=metrics,
            run_dir=str(run_dir),
            artifacts=artifacts,
            wallclock_sec=time.time() - started,
            n_train_episodes=len(episodes),
            ignored_parameters=ignored,
        )
    except Exception as exc:  # noqa: BLE001 - 失败信息结构化留给 T9 自修复消费
        tb = traceback.format_exc()
        logs_path = run_dir / "logs.txt"
        logs_path.write_text(f"status=failed\nerror={exc}\n\n{tb}", encoding="utf-8")
        artifacts["logs.txt"] = str(logs_path)
        return RunResult(
            spec=spec,
            status="failed",
            run_dir=str(run_dir),
            artifacts=artifacts,
            error=f"{type(exc).__name__}: {exc}",
            wallclock_sec=time.time() - started,
            ignored_parameters=ignored,
        )
    finally:
        if venv is not None:
            venv.close()