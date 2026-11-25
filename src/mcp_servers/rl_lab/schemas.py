"""RL Lab 数据契约：实验 DSL 展开的 run 规格、结果与统一产物 schema（FR-16/17）。

DSL（T7）+ RunSpec → 执行 → 统一指标/产物，供统计分析（T12）、前端（T15）消费。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RunStatus = Literal["success", "failed", "skipped"]
ArmRole = Literal["control", "treatment"]


class RunSpec(BaseModel):
    """单次训练规格（一个实验臂 × 一个种子）。"""

    exp_id: str
    arm_name: str
    arm_role: ArmRole
    seed: int
    env_id: str
    algorithm: str
    parameters: dict[str, Any] = Field(default_factory=dict)  # 宽松收纳（执行层按白名单消费）
    total_timesteps: int
    n_envs: int = 1
    eval_episodes: int = 20
    metrics: list[str] = Field(default_factory=list)
    threshold: float | None = None  # steps_to_threshold / success 判定阈值（None=按环境默认）
    reward_variant: str = "dense"
    notes: str = ""

    @property
    def run_key(self) -> str:
        return f"{self.exp_id}/{self.arm_name}/seed{self.seed}"


class RunMetrics(BaseModel):
    """统一指标 schema（缺失=None；跨臂/跨种子按同名列聚合）。"""

    success_rate: float | None = None
    mean_return: float | None = None
    return_std: float | None = None
    episode_length_mean: float | None = None
    steps_to_threshold: int | None = None


class RunResult(BaseModel):
    spec: RunSpec
    status: RunStatus
    metrics: RunMetrics = Field(default_factory=RunMetrics)
    run_dir: str = ""
    artifacts: dict[str, str] = Field(default_factory=dict)  # 文件名 → 绝对路径
    error: str = ""
    wallclock_sec: float = 0.0
    n_train_episodes: int = 0
    ignored_parameters: list[str] = Field(default_factory=list)  # 未识别、未生效的参数（留痕）


class ArmStats(BaseModel):
    """单臂跨种子聚合（均值/标准差按指标列）。"""

    arm_name: str
    arm_role: str
    n_success: int
    n_failed: int
    metric_mean: dict[str, float] = Field(default_factory=dict)
    metric_std: dict[str, float] = Field(default_factory=dict)


class BatchResult(BaseModel):
    exp_id: str
    n_runs: int
    n_success: int
    n_failed: int
    duration_sec: float
    arm_stats: list[ArmStats] = Field(default_factory=list)
    results: list[RunResult] = Field(default_factory=list)
    summary_dir: str = ""