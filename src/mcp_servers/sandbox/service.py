"""沙箱聚合服务：静态门禁 → 后端执行 → 结构化回收。"""

from __future__ import annotations

import uuid
from pathlib import Path

from mcp_servers.sandbox.backends.base import SandboxBackend, SandboxUnavailable
from mcp_servers.sandbox.backends.docker import DockerSandboxBackend
from mcp_servers.sandbox.backends.local import LocalSubprocessBackend
from mcp_servers.sandbox.policy import lint_source
from mcp_servers.sandbox.schemas import (
    EnvSnapshot,
    ExecutionRequest,
    ExecutionResult,
    PolicyViolation,
)
from robo_scientist.config import Settings, get_settings


class SandboxService:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        backend: str | None = None,
        work_root: str | Path | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.backends: dict[str, SandboxBackend] = {
            "local": LocalSubprocessBackend(),
            "docker": DockerSandboxBackend(),
        }
        self.backend_name = backend or self.settings.robo_sandbox_backend
        self.work_root = Path(
            work_root or (Path(self.settings.robo_data_dir) / "sandbox" / "runs")
        )

    def select_backend(self, name: str | None = None) -> SandboxBackend:
        key = name or self.backend_name
        if key not in self.backends:
            raise SandboxUnavailable(f"未知沙箱后端：{key}（可选 local/docker）")
        return self.backends[key]

    def lint(self, source: str) -> list[PolicyViolation]:
        return lint_source(source)

    async def run(
        self,
        source: str,
        *,
        stdin_data: str = "",
        timeout_sec: int | None = None,
        memory_mb: int | None = None,
        cpu_count: int | None = None,
        env_vars: dict[str, str] | None = None,
        backend: str | None = None,
        run_id: str | None = None,
    ) -> ExecutionResult:
        run_id = run_id or uuid.uuid4().hex[:12]
        request = ExecutionRequest(
            source=source,
            stdin_data=stdin_data,
            timeout_sec=timeout_sec or self.settings.robo_sandbox_timeout_sec,
            memory_mb=memory_mb or 1024,
            cpu_count=cpu_count,
            env_vars=env_vars or {},
            run_id=run_id,
        )

        # 第一层：静态门禁（违规不起进程）
        violations = lint_source(source)
        if violations:
            return ExecutionResult(
                run_id=run_id,
                status="policy_violation",
                violations=violations,
                error_message=f"静态门禁拦截 {len(violations)} 处",
            )

        sandbox = self.select_backend(backend)
        if not await sandbox.is_available():
            raise SandboxUnavailable(
                f"沙箱后端 '{sandbox.name}' 在当前环境不可用"
            )

        workdir = self.work_root / run_id
        return await sandbox.run(request, workdir)

    async def list_backends(self) -> dict[str, bool]:
        result: dict[str, bool] = {}
        for name, backend in self.backends.items():
            result[name] = await backend.is_available()
        return result

    def env_snapshot(self, backend: str | None = None) -> EnvSnapshot:
        sandbox = self.select_backend(backend)
        return sandbox.snapshot(ExecutionRequest(source="", timeout_sec=0))
