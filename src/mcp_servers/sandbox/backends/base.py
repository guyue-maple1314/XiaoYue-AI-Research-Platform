"""沙箱后端协议与公共工具。"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Protocol

from mcp_servers.sandbox.schemas import EnvSnapshot, ExecutionRequest, ExecutionResult, FileArtifact

MAX_STREAM_CHARS = 1_000_000  # stdout/stderr 各最多回收 1MB
MAX_ARTIFACT_BYTES_FOR_HASH = 20 * 1024 * 1024


class SandboxUnavailable(RuntimeError):
    """后端在当前机器不可用（如未安装 Docker）。"""


class SandboxBackend(Protocol):
    name: str

    async def is_available(self) -> bool: ...

    async def run(self, request: ExecutionRequest, workdir: Path) -> ExecutionResult: ...

    def snapshot(self, request: ExecutionRequest) -> EnvSnapshot: ...


def collect_artifacts(workdir: Path, exclude: set[str]) -> list[FileArtifact]:
    """扫描工作目录产物（默认只收 script.py 之外的文件）。"""
    artifacts: list[FileArtifact] = []
    for root, _dirs, files in os.walk(workdir):
        for fname in files:
            abs_path = Path(root) / fname
            rel = abs_path.relative_to(workdir).as_posix()
            if rel in exclude:
                continue
            size = abs_path.stat().st_size
            sha = ""
            if size <= MAX_ARTIFACT_BYTES_FOR_HASH:
                h = hashlib.sha256()
                with abs_path.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                sha = h.hexdigest()
            artifacts.append(FileArtifact(
                relative_path=rel,
                absolute_path=str(abs_path),
                num_bytes=size,
                sha256=sha,
            ))
    artifacts.sort(key=lambda a: a.relative_path)
    return artifacts
