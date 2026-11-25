"""骨架冒烟测试：验证包可导入、配置可加载。"""

from robo_scientist import __version__
from robo_scientist.config import Settings, get_settings


def test_version():
    assert isinstance(__version__, str) and "." in __version__


def test_settings_defaults():
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.intern_model_planner == "intern-s2"
    assert s.intern_rate_limit_rpm == 30
    assert s.robo_sandbox_backend in {"local", "docker"}
    assert s.fallback_models  # 非空降级链


def test_settings_singleton():
    assert get_settings() is get_settings()
