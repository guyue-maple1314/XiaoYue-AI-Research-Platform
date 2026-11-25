"""docker 后端：--network=none 隔离容器（评测/交付形态）。

安全边界由容器运行时提供：禁网、只读根文件系统、内存/CPU 限额、
非 root 用户、tmpfs /tmp；workdir 以卷挂载，runner 与 agent 脚本随卷进入容器，
不依赖镜像内部目录布局。
"""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from mcp_servers.sandbox.backends.base import (
    MAX_STREAM_CHARS,
    SandboxUnavailable,
    collect_artifacts,
)
from mcp_servers.sandbox.env_snapshot import make_snapshot
from mcp_servers.sandbox.schemas import EnvSnapshot, ExecutionRequest, ExecutionResult

_RUNNER = Path(__file__).resolve().parent.parent / "_runner.py"
_SCRIPT_NAME = "agent_script.py"
_RUNNER_NAME = ".robo_runner.py"
_DEFAULT_IMAGE = "robo-scientist-core:dev"


class DockerSandboxBackend:
    name = "docker"

    def __init__(self, image: str = _DEFAULT_IMAGE) -> None:
        self.image = image

    async def is_available(self) -> bool:
        if shutil.which("docker") is None:
            return False
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker", "info",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            return await proc.wait() == 0
        except OSError:
            return False

    async def _image_digest(self) -> str | None:
        proc = await asyncio.create_subprocess_exec(
            "docker", "image", "inspect", self.image, "--format", "{{.Id}}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await proc.communicate()
        if proc.returncode != 0:
            return None
        return out.decode().strip() or None

    def snapshot(self, request: ExecutionRequest, digest: str | None = None) -> EnvSnapshot:
        return make_snapshot(
            self.name,
            image_digest=digest,
            limits={
                "timeout_sec": request.timeout_sec,
                "memory_mb": request.memory_mb,
                "cpu_count": request.cpu_count or 1,
                "network": "none",
                "image": self.image,
            },
        )

    async def run(self, request: ExecutionRequest, workdir: Path) -> ExecutionResult:
        if not await self.is_available():
            raise SandboxUnavailable(
                "Docker 后端不可用：未检测到可用 docker（安装 Docker Desktop/Engine 后重试，"
                "或使用 ROBO_SANDBOX_BACKEND=local）"
            )
        workdir.mkdir(parents=True, exist_ok=True)
        script_path = workdir / _SCRIPT_NAME
        script_path.write_text(request.source, encoding="utf-8")
        shutil.copy(_RUNNER, workdir / _RUNNER_NAME)

        digest = await self._image_digest()
        cpus = str(request.cpu_count or 1)
        cmd = [
            "docker", "run", "--rm", "-i",
            "--network", "none",
            "--memory", f"{request.memory_mb}m",
            "--cpus", cpus,
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,size=64m",
            "--user", f"{os.getuid() if os.name != 'nt' else 1000}:1000",
            "-v", f"{workdir.resolve()}:/work",
            "-w", "/work",
            self.image,
            "python", "-I", "-X", "utf8",
            f"/work/{_RUNNER_NAME}", "/work", f"/work/{_SCRIPT_NAME}",
        ]
        env_flags: list[str] = []
        for key, value in request.env_vars.items():
            if key.upper().startswith("PYTHON"):
                continue
            env_flags += ["-e", f"{key}={value}"]
        cmd[cmd.index(self.image):cmd.index(self.image)] = env_flags

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(
                proc.communicate(input=request.stdin_data.encode()),
                timeout=request.timeout_sec + 15,  # 容器启停宽限
            )
            timed_out = False
        except TimeoutError:
            timed_out = True
            proc.kill()
            out, err = await proc.communicate()

        stdout = out.decode("utf-8", errors="replace")[:MAX_STREAM_CHARS]
        stderr = err.decode("utf-8", errors="replace")[:MAX_STREAM_CHARS]
        status = "timeout" if timed_out else ("success" if proc.returncode == 0 else "runtime_error")
        return ExecutionResult(
            run_id=request.run_id,
            status=status,  # type: ignore[arg-type]
            exit_code=proc.returncode,
            stdout=stdout,
            stderr=stderr,
            duration_sec=0.0,
            timed_out=timed_out,
            artifacts=collect_artifacts(
                workdir, exclude={_SCRIPT_NAME, _RUNNER_NAME}
            ),
            env=self.snapshot(request, digest),
            error_message=None if status == "success" else f"docker exit {proc.returncode}",
        )
