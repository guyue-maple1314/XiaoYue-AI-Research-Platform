"""pytest 公共 fixtures。"""

from __future__ import annotations

from pathlib import Path

import pytest

from robo_scientist.config import Settings
from robo_scientist.gateway.client import ModelGateway


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        intern_api_key="test-key",
        robo_data_dir=tmp_path,
        intern_rate_limit_rpm=10000,  # 测试中不限流
    )


@pytest.fixture
def gateway(settings: Settings, tmp_path: Path) -> ModelGateway:
    gw = ModelGateway(settings, db_path=tmp_path / "gateway.sqlite3")
    yield gw
    gw.db.close()


@pytest.fixture
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """消除重试退避等待。"""

    async def _instant(_: float) -> None:
        return None

    monkeypatch.setattr("robo_scientist.gateway.client.asyncio.sleep", _instant)
