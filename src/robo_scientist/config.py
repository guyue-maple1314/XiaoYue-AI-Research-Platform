"""全局配置：从环境变量 / .env 读取，集中校验。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """运行配置。字段名与 .env.example 中的变量一一对应。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- 书生 API ----
    intern_api_key: str = Field(default="", alias="INTERN_API_KEY")
    intern_base_url: str = Field(
        default="https://chat.intern-ai.org.cn/api/v1/", alias="INTERN_BASE_URL"
    )
    intern_model_planner: str = Field(default="intern-s2", alias="INTERN_MODEL_PLANNER")
    intern_model_vision: str = Field(
        default="internvl3.5-latest", alias="INTERN_MODEL_VISION"
    )
    intern_model_search: str = Field(default="intern-s1-pro", alias="INTERN_MODEL_SEARCH")
    intern_model_light: str = Field(
        default="intern-s2-preview-35b", alias="INTERN_MODEL_LIGHT"
    )
    intern_rate_limit_rpm: int = Field(default=30, alias="INTERN_RATE_LIMIT_RPM")
    intern_fallback_chain: str = Field(
        default="intern-s2-preview-35b,intern-s1-mini", alias="INTERN_FALLBACK_CHAIN"
    )

    # ---- 运行 ----
    robo_env: str = Field(default="dev", alias="ROBO_ENV")
    robo_data_dir: Path = Field(default=Path("./data"), alias="ROBO_DATA_DIR")
    robo_log_level: str = Field(default="INFO", alias="ROBO_LOG_LEVEL")
    robo_sandbox_backend: str = Field(default="local", alias="ROBO_SANDBOX_BACKEND")
    robo_sandbox_timeout_sec: int = Field(default=600, alias="ROBO_SANDBOX_TIMEOUT_SEC")
    #: 交互演示预算：>0 时在方案生成阶段就把每 run 步数压到该值（0=不覆盖）
    robo_demo_timesteps: int = Field(default=0, alias="ROBO_DEMO_TIMESTEPS")
    #: 交互演示种子（逗号分隔，如 "0,1"）；非空时在方案阶段替换种子集合
    robo_demo_seeds: str = Field(default="", alias="ROBO_DEMO_SEEDS")
    #: 安全护栏：单次执行允许的最大 run 数（超出直接拒绝，避免一次点击跑满机器）
    robo_max_runs_guard: int = Field(default=16, alias="ROBO_MAX_RUNS_GUARD")
    #: 安全护栏：单 run 允许的最大训练步数
    robo_max_steps_guard: int = Field(default=1_000_000, alias="ROBO_MAX_STEPS_GUARD")

    # ---- API 服务 ----
    robo_api_host: str = Field(default="0.0.0.0", alias="ROBO_API_HOST")
    robo_api_port: int = Field(default=8000, alias="ROBO_API_PORT")
    robo_api_token: str = Field(default="dev-token-change-me", alias="ROBO_API_TOKEN")

    # ---- A2A 实验服务（T10）----
    robo_a2a_host: str = Field(default="127.0.0.1", alias="ROBO_A2A_HOST")
    robo_a2a_port: int = Field(default=9990, alias="ROBO_A2A_PORT")

    # ---- 可选第三方 OpenAI 兼容端点 ----
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="", alias="OPENAI_BASE_URL")

    # ---- 文献检索（T4）----
    unpaywall_email: str = Field(default="", alias="UNPAYWALL_EMAIL")
    semantic_scholar_api_key: str = Field(default="", alias="SEMANTIC_SCHOLAR_API_KEY")
    literature_http_timeout_sec: float = Field(default=20.0, alias="LITERATURE_HTTP_TIMEOUT_SEC")
    literature_user_agent: str = Field(
        default="XiaoYue/0.1 (+https://github.com/guyue-maple1314/XiaoYue-AI-Research-Platform)",
        alias="LITERATURE_USER_AGENT",
    )
    #: Crossref / OpenAlex polite pool 联系邮箱（不带会被限流 429）
    literature_mailto: str = Field(default="", alias="LITERATURE_MAILTO")

    @property
    def literature_contact_email(self) -> str:
        """polite pool 邮箱：优先 LITERATURE_MAILTO，其次 UNPAYWALL_EMAIL，最后兜底常量。"""
        return self.literature_mailto or self.unpaywall_email or "team@xiaoyue.local"

    @property
    def fallback_models(self) -> list[str]:
        return [m.strip() for m in self.intern_fallback_chain.split(",") if m.strip()]

    @property
    def api_configured(self) -> bool:
        return bool(self.intern_api_key) and self.intern_api_key != "请填入你的书生API_KEY"

    def ensure_dirs(self) -> None:
        """创建运行期数据目录。"""
        for sub in ("db", "papers", "runs", "logs", "exports", "sandbox"):
            (self.robo_data_dir / sub).mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
