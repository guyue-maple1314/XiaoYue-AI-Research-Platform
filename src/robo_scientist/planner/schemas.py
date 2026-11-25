"""T7 数据契约：可证伪假设 + 实验方案 DSL（执行者无关，RL/ROS2 场景共用）。

DSL 是 T8 RL 实验 MCP 与 T18 ROS2 MCP 的统一输入；state.ExperimentSpec 是其在
LangGraph 状态中的轻量投影（to_state_spec 互转）。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Scenario = Literal["rl", "ros2"]
ArmRole = Literal["control", "treatment"]
TestKind = Literal[
    "t_test", "mannwhitneyu", "wilcoxon", "kruskal_wallis", "anova",
    "bootstrap", "permutation", "chi2", "other",
]
StopOperator = Literal[">=", "<=", ">", "<", "=="]


class ResearchHypothesis(BaseModel):
    """可证伪研究假设：H1/H0、三类变量、判据、文献证据 id（TR-7.2 评分对象）。"""

    id: str = ""  # 留空由生成方自动分配 H1/H2/...
    question: str = ""
    statement: str  # H1
    null_hypothesis: str  # H0
    independent_variables: list[str] = Field(default_factory=list)  # 自变量（被操纵）
    dependent_variables: list[str] = Field(default_factory=list)  # 因变量（被观测）
    controlled_variables: list[str] = Field(default_factory=list)  # 控制变量
    expected_effect: str = ""  # 预期效应方向与幅度
    falsification_criteria: str = ""  # 可证伪判据（什么结果会否定 H1）
    evidence_ids: list[str] = Field(default_factory=list)  # 支撑证据（须真实存在）
    rationale: str = ""
    priority: int = 5  # PI 排序分 1-10，越高越优先


class ArmConfig(BaseModel):
    """实验臂：对照组/处理组的完整参数（差异参数即自变量的操作化）。

    parameters 放宽为 Any：真实实验中存在列表/嵌套结构参数（如网络结构 hidden_sizes），
    执行层按白名单消费（不认识的参数留痕不生效）。
    """

    name: str
    role: ArmRole
    parameters: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class PowerConfig(BaseModel):
    """统计功效先验：决定每臂最少重复数（见 power.suggested_repeats）。"""

    min_effect_size: float = 0.8  # 标准化最小可检测效应（Cohen's d）
    alpha: float = 0.05
    power: float = 0.8
    suggested_repeats: int = 0  # 由功效公式回填（0=未计算）


class Budget(BaseModel):
    total_timesteps: int = 0  # RL：总环境步；ROS2：总 episode 步预算同义
    total_episodes: int = 0
    wallclock_minutes: int = 0
    max_runs: int = 0  # 臂数 × 种子数上限（0=不校验）


class StoppingCondition(BaseModel):
    metric: str
    operator: StopOperator = ">="
    threshold: float = 0.0
    min_episodes: int = 0  # 至少观测多少 episode/步后才允许判定


class ExperimentDSL(BaseModel):
    """实验方案 DSL（FR-14）。静态预检见 validator.validate_dsl。"""

    id: str
    name: str
    scenario: Scenario = "rl"
    hypothesis_id: str = ""
    env_id: str
    algorithm: str
    arms: list[ArmConfig] = Field(default_factory=list)  # 恰好 1 control + ≥1 treatment
    param_grid: dict[str, list[float | int | str]] = Field(default_factory=dict)
    seeds: list[int] = Field(default_factory=lambda: [0, 1, 2])
    n_repeats: int = 3  # 每臂重复数（= 种子数）
    primary_metric: str = ""
    metrics: list[str] = Field(default_factory=list)
    statistical_tests: list[TestKind] = Field(default_factory=list)
    power: PowerConfig = Field(default_factory=PowerConfig)
    budget: Budget = Field(default_factory=Budget)
    stopping_conditions: list[StoppingCondition] = Field(default_factory=list)
    notes: str = ""

    def control_arm(self) -> ArmConfig | None:
        controls = [a for a in self.arms if a.role == "control"]
        return controls[0] if len(controls) == 1 else None

    def treatment_arms(self) -> list[ArmConfig]:
        return [a for a in self.arms if a.role == "treatment"]

    def to_state_spec(self) -> ExperimentSpec:  # noqa: F821 - 延迟导入避免循环
        """投影到 LangGraph 状态的轻量 ExperimentSpec（T3 契约保持兼容）。"""
        from robo_scientist.orchestrator.state import ExperimentSpec

        primary = self.treatment_arms()[0] if self.treatment_arms else None
        return ExperimentSpec(
            id=self.id,
            name=self.name,
            scenario=self.scenario,
            env_id=self.env_id,
            algorithm=self.algorithm,
            parameters=dict(primary.parameters) if primary else {},
            seeds=list(self.seeds),
            budget=self.budget.model_dump(exclude_defaults=True),
            metrics=list(self.metrics),
            dsl_json=self.model_dump_json(),
        )
