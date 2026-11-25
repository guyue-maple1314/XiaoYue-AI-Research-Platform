"""TR-5.1 local 后端真实子进程执行测试（Windows Job Object / POSIX rlimit）。"""

from __future__ import annotations

import platform

import pytest

from mcp_servers.sandbox.backends.base import SandboxUnavailable
from mcp_servers.sandbox.service import SandboxService

pytestmark = pytest.mark.skipif(
    platform.python_implementation() != "CPython", reason="audit hooks 依赖 CPython"
)


def test_runner_module_is_importable():
    """回归：_runner 作为子进程脚本，导入时不得读取 sys.argv（否则 IndexError）。"""
    import importlib

    mod = importlib.import_module("mcp_servers.sandbox._runner")
    assert mod.ROOT == "" and mod.SCRIPT == ""
    assert callable(mod.main)


async def test_whitelisted_computation_succeeds(sandbox_service: SandboxService):
    src = (
        "import json, math\n"
        "total = sum(i*i for i in range(1000))\n"
        "with open('result.json', 'w') as f:\n"
        "    json.dump({'total': total, 'pi': math.pi}, f)\n"
        "print('TOTAL', total)\n"
    )
    res = await sandbox_service.run(src, timeout_sec=30, memory_mb=512)
    assert res.status == "success", res.stderr
    assert res.exit_code == 0
    assert "TOTAL 332833500" in res.stdout
    assert res.duration_sec >= 0
    # 产物结构化回收
    names = {a.relative_path for a in res.artifacts}
    assert "result.json" in names
    artifact = next(a for a in res.artifacts if a.relative_path == "result.json")
    assert artifact.num_bytes > 0 and len(artifact.sha256) == 64
    # 环境快照
    assert res.env is not None
    assert res.env.backend == "local"
    assert res.env.python_version.startswith("3.")
    assert res.env.limits["network"].startswith("denied")


async def test_stdin_is_injected(sandbox_service: SandboxService):
    src = "import sys\nprint(sys.stdin.read().strip().upper())\n"
    res = await sandbox_service.run(src, stdin_data="hello sandbox", timeout_sec=30)
    assert res.status == "success"
    assert "HELLO SANDBOX" in res.stdout


async def test_runtime_error_structured(sandbox_service: SandboxService):
    res = await sandbox_service.run("1 / 0\n", timeout_sec=30)
    assert res.status == "runtime_error"
    assert res.exit_code != 0
    assert "ZeroDivisionError" in res.stderr
    assert res.error_message and "退出码" in res.error_message


async def test_timeout_kills_infinite_loop(sandbox_service: SandboxService):
    res = await sandbox_service.run("while True:\n    pass\n", timeout_sec=2, memory_mb=256)
    assert res.status == "timeout"
    assert res.timed_out is True
    assert res.duration_sec < 25
    assert "2s" in (res.error_message or "")


async def test_static_violation_never_spawns(sandbox_service: SandboxService, tmp_path):
    res = await sandbox_service.run("import requests\nrequests.get('http://evil.example')\n")
    assert res.status == "policy_violation"
    assert res.violations and res.violations[0].code == "RS2001"
    assert res.violations[0].line == 1
    # 未创建 run 工作目录
    assert not (tmp_path / "runs" / res.run_id).exists()


async def test_audit_blocks_path_escape(sandbox_service: SandboxService, tmp_path):
    outside = tmp_path / "escape_target"
    outside.mkdir()
    target_file = outside / "x.txt"
    src = f"open(r'{target_file}', 'w').write('pwned')\n"
    res = await sandbox_service.run(src, timeout_sec=30)
    assert res.status == "runtime_error"
    codes = {v.code for v in res.violations}
    assert "RS1003" in codes
    assert not target_file.exists()


async def test_audit_blocks_dynamic_network(sandbox_service: SandboxService):
    # importlib 动态绕过静态门禁 -> 运行时 audit hook 兜底
    src = (
        "import importlib\n"
        "socket = importlib.import_module('socket')\n"
        "socket.socket().connect(('127.0.0.1', 9))\n"
    )
    res = await sandbox_service.run(src, timeout_sec=30)
    assert res.status == "runtime_error"
    assert "RS1001" in {v.code for v in res.violations}
    assert "PermissionError" in res.stderr


async def test_audit_blocks_dynamic_subprocess(sandbox_service: SandboxService):
    src = (
        "import importlib\n"
        "sp = importlib.import_module('subprocess')\n"
        "sp.run(['python', '-c', 'print(1)'])\n"
    )
    res = await sandbox_service.run(src, timeout_sec=30)
    assert res.status == "runtime_error"
    assert "RS1002" in {v.code for v in res.violations}


async def test_python_env_overrides_rejected(sandbox_service: SandboxService):
    res = await sandbox_service.run(
        "print('ok')\n", env_vars={"PYTHONPATH": "C:\\evil"}, timeout_sec=30
    )
    assert res.status == "policy_violation"
    assert "PYTHONPATH" in (res.error_message or "")


async def test_allowed_extra_env_var(sandbox_service: SandboxService):
    src = "import os\nprint('MUJOCO=' + os.environ.get('MUJOCO_GL', ''))\n"
    res = await sandbox_service.run(src, env_vars={"MUJOCO_GL": "egl"}, timeout_sec=30)
    assert res.status == "success", res.stderr
    assert "MUJOCO=egl" in res.stdout


async def test_lint_and_snapshot_tools(sandbox_service: SandboxService):
    lint_ok = sandbox_service.lint("print(1)\n")
    assert lint_ok == []
    snap = sandbox_service.env_snapshot()
    assert snap.backend == "local"
    assert snap.executable
    backends = await sandbox_service.list_backends()
    assert backends["local"] is True


async def test_docker_backend_unavailable_or_skipped(sandbox_service: SandboxService):
    available = await sandbox_service.backends["docker"].is_available()
    if available:
        pytest.skip("本机装有 Docker，TR-5.2 容器执行在 T17 镜像就绪后另测")
    with pytest.raises(SandboxUnavailable, match="Docker 后端不可用|docker"):
        await sandbox_service.run("print(1)\n", backend="docker", timeout_sec=30)
