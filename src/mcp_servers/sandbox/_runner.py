"""沙箱执行器（在受限子进程内运行，勿手动调用）。

用法：python _runner.py <workdir> <script.py>

第一层（AST 静态门禁）在父进程；本文件是第二层：通过 sys.addaudithook
在解释器层拦截网络套接字、进程派生、workdir 之外的写/删操作与原生库加载。
"""

from __future__ import annotations

import os
import sys

#: 由 main() 在子进程内填充；被导入时保持空值，避免 sys.argv 越界
ROOT = ""
SCRIPT = ""

_WRITE_CHARS = frozenset("wax+")

_NETWORK_EVENTS = frozenset({
    "socket.bind",
    "socket.connect",
    "socket.connect_ex",
    "socket.sendto",
    "socket.getaddrinfo",
    "socket.gethostbyname",
    "socket.gethostbyaddr",
})

_PROCESS_EVENTS = frozenset({
    "subprocess.Popen",
    "os.system",
    "os.fork",
    "os.forkpty",
    "os.exec",
    "os.spawn",
    "os.posix_spawn",
})

_NATIVE_EVENTS = frozenset({"ctypes.dlopen", "_ctypes.dlopen", "ctypes.load_library"})

_PATH_WRITE_EVENTS = frozenset({
    "os.mkdir",
    "os.makedirs",
    "os.rmdir",
    "os.remove",
    "os.unlink",
    "os.rename",
    "os.replace",
    "os.link",
    "os.symlink",
    "os.chmod",
    "os.chown",
})


def _decode(path: object) -> str:
    if isinstance(path, bytes):
        return os.fsdecode(path)
    return str(path)


def _ensure_within(path: object) -> None:
    raw = _decode(path)
    target = os.path.abspath(raw if os.path.isabs(raw) else os.path.join(ROOT, raw))
    if target != ROOT and not target.startswith(ROOT + os.sep):
        raise PermissionError(f"RS1003 path escapes sandbox workdir: {raw}")


def _audit_hook(event: str, args: tuple) -> None:  # pragma: no cover - 在子进程内执行
    if event in _NETWORK_EVENTS:
        raise PermissionError("RS1001 network access is forbidden inside RoboScientist sandbox")
    if event in _PROCESS_EVENTS:
        raise PermissionError("RS1002 spawning processes is forbidden inside sandbox")
    if event in _NATIVE_EVENTS:
        raise PermissionError("RS1004 loading native libraries is forbidden inside sandbox")
    if event == "open" and args:
        mode = args[1] if len(args) > 1 and isinstance(args[1], str) else "r"
        if any(c in mode for c in _WRITE_CHARS):
            _ensure_within(args[0])
    elif event in _PATH_WRITE_EVENTS and args:
        _ensure_within(args[0])


def main() -> None:  # pragma: no cover - 在子进程内执行
    """子进程入口：注册审计钩子后以 __main__ 运行目标脚本。"""
    global ROOT, SCRIPT
    if len(sys.argv) < 3:
        raise SystemExit("用法：python _runner.py <workdir> <script.py>")
    ROOT = os.path.abspath(sys.argv[1])
    SCRIPT = sys.argv[2]

    sys.addaudithook(_audit_hook)

    import runpy

    runpy.run_path(SCRIPT, run_name="__main__")


if __name__ == "__main__":  # pragma: no cover
    main()
