"""沙箱执行数据契约。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RunStatus = Literal["success", "runtime_error", "timeout", "policy_violation", "killed", "backend_error"]


class PolicyViolation(BaseModel):
    line: int
    col: int = 0
    code: str  # RS2xxx
    message: str
    symbol: str = ""


class FileArtifact(BaseModel):
    relative_path: str
    absolute_path: str
    num_bytes: int
    sha256: str


class EnvSnapshot(BaseModel):
    backend: str
    python_version: str
    platform: str
    executable: str
    image_digest: str | None = None
    packages: dict[str, str] = Field(default_factory=dict)
    limits: dict[str, Any] = Field(default_factory=dict)


class ExecutionRequest(BaseModel):
    source: str
    stdin_data: str = ""
    timeout_sec: int = 600
    memory_mb: int = 1024
    cpu_count: int | None = None
    env_vars: dict[str, str] = Field(default_factory=dict)
    run_id: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExecutionResult(BaseModel):
    run_id: str
    status: RunStatus
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    truncated: bool = False
    duration_sec: float = 0.0
    timed_out: bool = False
    violations: list[PolicyViolation] = Field(default_factory=list)
    artifacts: list[FileArtifact] = Field(default_factory=list)
    env: EnvSnapshot | None = None
    error_message: str | None = None
