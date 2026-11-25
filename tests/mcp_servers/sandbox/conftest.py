"""沙箱测试公共 fixtures。"""

from __future__ import annotations

from pathlib import Path

import pytest

from mcp_servers.sandbox.service import SandboxService
from robo_scientist.config import Settings


@pytest.fixture
def sandbox_service(tmp_path: Path) -> SandboxService:
    settings = Settings(
        _env_file=None,
        intern_api_key="test-key",
        robo_data_dir=tmp_path,
        robo_sandbox_timeout_sec=60,
    )
    return SandboxService(settings, work_root=tmp_path / "runs")
