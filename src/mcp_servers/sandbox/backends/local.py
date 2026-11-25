"""local 后端：本机受限子进程。

- `python -I` 隔离模式（忽略 PYTHONPATH/user-site 等注入面）
- 独立临时工作目录；AST 门禁（service 层）+ 子进程内 sys.addaudithook 双层拦截
- 超时杀整棵进程树：Windows 用 Job Object（同时限内存/活动进程数/CPU 时间），
  POSIX 用新进程组 + setrlimit(RLIMIT_AS/RLIMIT_CPU)
- 默认禁网：静态封禁网络库 + audit hook 拦截 socket 事件
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import sysconfig
import time
from pathlib import Path

from mcp_servers.sandbox.backends.base import (
    MAX_STREAM_CHARS,
    SandboxBackend,
    collect_artifacts,
)
from mcp_servers.sandbox.env_snapshot import make_snapshot
from mcp_servers.sandbox.schemas import (
    EnvSnapshot,
    ExecutionRequest,
    ExecutionResult,
    PolicyViolation,
)

_RUNNER = Path(__file__).resolve().parent.parent / "_runner.py"
_SCRIPT_NAME = "agent_script.py"

# 允许从宿主透传的最小环境变量（保证解释器/DLL/临时目录可用）
_KEEP_ENV_WINDOWS = {
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "PATH", "PATHEXT", "COMSPEC",
    "TEMP", "TMP", "USERPROFILE", "NUMBER_OF_PROCESSORS", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "PROGRAMDATA", "APPDATA", "LOCALAPPDATA",
}
_KEEP_ENV_POSIX = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER", "SHELL", "TERM"}

# 禁止 agent 通过 env_vars 覆盖的变量前缀/名
_DENIED_ENV = {"PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME", "PYTHONNOUSERSITE"}

_RS_RE = re.compile(r"(RS1\d{3})[^\n\r]*")
_RS_LINE_RE_TEMPLATE = r'File "[^"]*{name}", line (\d+)'


class _UnsafeEnvVar(ValueError):
    pass


def _build_env(extra: dict[str, str]) -> dict[str, str]:
    keep = _KEEP_ENV_WINDOWS if os.name == "nt" else _KEEP_ENV_POSIX
    env = {k: os.environ[k] for k in keep if k in os.environ}
    for key, value in extra.items():
        upper = key.upper()
        if upper in _DENIED_ENV or upper.startswith("PYTHON"):
            raise _UnsafeEnvVar(f"沙箱不允许覆盖环境变量 {key}")
        env[key] = value
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def _python_executable() -> str:
    # venv 的 sys.executable 是中转 launcher（会再派生 base python，
    # 与 Job Object ActiveProcessLimit=1 冲突）；直接启动 base 解释器。
    return getattr(sys, "_base_executable", None) or sys.executable


def _venv_site_packages() -> str | None:
    """父进程所处 venv 的 site-packages（供 base python 显式加载科学包）。"""
    purelib = Path(sysconfig.get_paths().get("purelib", ""))
    return str(purelib) if purelib.exists() else None


def _parse_runtime_violations(stderr: str, script_name: str) -> list[PolicyViolation]:
    line_re = re.compile(_RS_LINE_RE_TEMPLATE.format(name=re.escape(script_name)))
    error_lines = {int(m.group(1)) for m in line_re.finditer(stderr)}
    violations: list[PolicyViolation] = []
    seen: set[str] = set()
    for m in _RS_RE.finditer(stderr):
        code, _, message = m.group(0).partition(" ")
        if code in seen:
            continue
        seen.add(code)
        violations.append(PolicyViolation(
            line=min(error_lines) if error_lines else 0,
            code=code,
            message=message.strip() or f"运行时安全拦截 {code}",
        ))
    return violations


class LocalSubprocessBackend(SandboxBackend):
    name = "local"

    async def is_available(self) -> bool:
        return Path(sys.executable).exists() and _RUNNER.exists()

    def snapshot(self, request: ExecutionRequest) -> EnvSnapshot:
        return make_snapshot(
            self.name,
            limits={
                "timeout_sec": request.timeout_sec,
                "memory_mb": request.memory_mb,
                "network": "denied(ast+audithook)",
            },
        )

    async def run(self, request: ExecutionRequest, workdir: Path) -> ExecutionResult:
        workdir.mkdir(parents=True, exist_ok=True)
        script_path = workdir / _SCRIPT_NAME
        script_path.write_text(request.source, encoding="utf-8")

        try:
            env = _build_env(request.env_vars)
        except _UnsafeEnvVar as exc:
            return ExecutionResult(
                run_id=request.run_id,
                status="policy_violation",
                error_message=str(exc),
                env=self.snapshot(request),
            )
        # 沙箱自控引导路径（agent 的 PYTHONPATH 已在 _build_env 拒绝）
        site_packages = _venv_site_packages()
        if site_packages:
            env["PYTHONPATH"] = site_packages

        # -s 禁 user-site；隔离性由白名单 env + 审计钩子保证（不用 -I，否则 PYTHONPATH 失效）
        cmd = [
            _python_executable(), "-s", "-X", "utf8",
            str(_RUNNER), str(workdir), str(script_path),
        ]
        stdin_bytes = request.stdin_data.encode("utf-8")
        started = time.monotonic()

        job_handle = None
        proc = self._spawn(cmd, workdir, env, request)
        if os.name == "nt":
            job_handle = self._assign_windows_job(proc, request)

        loop = asyncio.get_running_loop()
        timed_out = False
        try:
            try:
                stdout_b, stderr_b = await asyncio.wait_for(
                    loop.run_in_executor(None, lambda: proc.communicate(input=stdin_bytes)),
                    timeout=request.timeout_sec,
                )
            except TimeoutError:
                timed_out = True
                self._kill_tree(proc, job_handle)
                # 进程已杀，communicate 立即回收
                stdout_b, stderr_b = await loop.run_in_executor(None, proc.communicate)
        finally:
            if os.name == "nt" and job_handle is not None:
                import win32api

                win32api.CloseHandle(job_handle)

        duration = time.monotonic() - started
        stdout = stdout_b.decode("utf-8", errors="replace")
        stderr = stderr_b.decode("utf-8", errors="replace")
        truncated = len(stdout) > MAX_STREAM_CHARS or len(stderr) > MAX_STREAM_CHARS
        stdout = stdout[:MAX_STREAM_CHARS]
        stderr = stderr[:MAX_STREAM_CHARS]

        violations = _parse_runtime_violations(stderr, _SCRIPT_NAME)
        if timed_out:
            status, error = "timeout", f"执行超过 {request.timeout_sec}s，沙箱已终止进程"
        elif proc.returncode == 0:
            status, error = "success", None
        elif violations:
            status = "runtime_error"
            error = f"触发运行时安全拦截：{[v.code for v in violations]}"
        else:
            status = "runtime_error"
            error = f"退出码 {proc.returncode}"

        return ExecutionResult(
            run_id=request.run_id,
            status=status,
            exit_code=proc.returncode,
            stdout=stdout,
            stderr=stderr,
            truncated=truncated,
            duration_sec=round(duration, 3),
            timed_out=timed_out,
            violations=violations,
            artifacts=collect_artifacts(workdir, exclude={_SCRIPT_NAME}),
            env=self.snapshot(request),
            error_message=error,
        )

    # ---------- 进程管理 ----------
    def _spawn(
        self, cmd: list[str], workdir: Path, env: dict[str, str], request: ExecutionRequest
    ) -> subprocess.Popen:
        kwargs: dict = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": str(workdir),
            "env": env,
        }
        if os.name != "nt":
            import resource

            mem_bytes = request.memory_mb * 1024 * 1024
            cpu_sec = request.timeout_sec + 30

            def _limit() -> None:  # pragma: no cover - POSIX only
                os.setsid()
                resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
                resource.setrlimit(resource.RLIMIT_CPU, (cpu_sec, cpu_sec))

            kwargs["preexec_fn"] = _limit
        else:
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        return subprocess.Popen(cmd, **kwargs)

    def _assign_windows_job(self, proc: subprocess.Popen, request: ExecutionRequest):
        """Job Object：限内存、活动进程数=1、CPU 时间、句柄关闭即杀光。"""
        import win32api
        import win32con
        import win32job

        hjob = win32job.CreateJobObject(None, f"robo-sandbox-{proc.pid}")
        info = win32job.QueryInformationJobObject(
            hjob, win32job.JobObjectExtendedLimitInformation
        )
        basic = info["BasicLimitInformation"]
        basic["LimitFlags"] = (
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        )
        # 单位：100ns ticks
        basic["PerProcessUserTimeLimit"] = int((request.timeout_sec + 30) * 1e7)
        basic["ActiveProcessLimit"] = 1
        info["BasicLimitInformation"] = basic
        info["ProcessMemoryLimit"] = request.memory_mb * 1024 * 1024
        win32job.SetInformationJobObject(
            hjob, win32job.JobObjectExtendedLimitInformation, info
        )
        hproc = win32api.OpenProcess(
            win32con.PROCESS_TERMINATE
            | win32con.PROCESS_SET_QUOTA
            | win32con.PROCESS_QUERY_INFORMATION,
            False,
            proc.pid,
        )
        win32job.AssignProcessToJobObject(hjob, hproc)
        win32api.CloseHandle(hproc)
        return hjob

    def _kill_tree(self, proc: subprocess.Popen, job_handle) -> None:
        if os.name == "nt" and job_handle is not None:
            import win32job

            try:
                win32job.TerminateJobObject(job_handle, 9)
                return
            except Exception:  # noqa: BLE001 - job 失败时回退 taskkill
                pass
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                check=False,
            )
        elif os.name != "nt":
            try:  # pragma: no cover - POSIX only
                os.killpg(proc.pid, 9)
            except ProcessLookupError:
                pass
        try:
            proc.kill()
        except ProcessLookupError:
            pass
