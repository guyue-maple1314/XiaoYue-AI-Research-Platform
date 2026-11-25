"""静态安全门禁：AST 扫描 agent 生成代码，阻断网络/进程逃逸/动态执行。

纵深防御的第一层（第二层是子进程内的 sys.addaudithook 运行时拦截）。
"""

from __future__ import annotations

import ast

from mcp_servers.sandbox.schemas import PolicyViolation

# 整根禁止：import <root> 后即可触及网络/进程/原生逃逸面
BLOCKED_IMPORT_ROOTS = frozenset({
    "socket",
    "ssl",
    "http",            # http.client / http.server
    "urllib",          # urllib.request（urllib.parse 精确放行）
    "requests",
    "httpx",
    "aiohttp",
    "websocket",
    "websockets",
    "ftplib",
    "smtplib",
    "telnetlib",
    "poplib",
    "imaplib",
    "nntplib",
    "subprocess",
    "ctypes",
    "cffi",
    "multiprocessing",
    "threading",
    "_thread",
    "pty",
    "winreg",
    "mmap",
})

# from ... import 场景的精确阻断（root 已封的不必重复列）
BLOCKED_IMPORT_EXACT = frozenset({
    "urllib.request",
    "urllib.error",
    "http.client",
    "http.server",
})

# 允许的深层精确导入（即便其 root 被封）
ALLOWED_IMPORT_EXACT = frozenset({"urllib.parse"})

# 模块级危险调用（前缀匹配，覆盖 os.execv/os.spawnl 等整族）
BLOCKED_CALL_PREFIXES = (
    "os.system",
    "os.popen",
    "os.exec",
    "os.spawn",
    "os.fork",
    "os.kill",
    "os.posix_spawn",
    "os.startfile",
    "shutil.rmtree",
    "shutil.move",
)

BLOCKED_BUILTINS = frozenset({"__import__", "eval", "exec", "compile", "input", "breakpoint"})


def _dotted(func: ast.AST) -> str:
    parts: list[str] = []
    node: ast.AST | None = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _is_blocked_call(dotted: str) -> bool:
    # 前缀族匹配：os.exec 覆盖 os.execv/os.execve，os.kill 覆盖 os.killpg
    return any(dotted == p or dotted.startswith(p) for p in BLOCKED_CALL_PREFIXES)


def _violation(node: ast.AST, code: str, message: str, symbol: str = "") -> PolicyViolation:
    return PolicyViolation(
        line=getattr(node, "lineno", 0),
        col=getattr(node, "col_offset", 0),
        code=code,
        message=message,
        symbol=symbol,
    )


def lint_source(source: str) -> list[PolicyViolation]:
    """返回违规列表；空列表表示通过静态门禁。"""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [PolicyViolation(
            line=exc.lineno or 0,
            col=exc.offset or 0,
            code="RS2000",
            message=f"语法错误：{exc.msg}",
        )]

    violations: list[PolicyViolation] = []

    for node in ast.walk(tree):
        # import x / import x.y
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in ALLOWED_IMPORT_EXACT:
                    continue
                root = alias.name.split(".")[0]
                if root in BLOCKED_IMPORT_ROOTS:
                    violations.append(_violation(
                        node, "RS2001",
                        f"沙箱禁止导入模块 '{alias.name}'（网络/进程/原生逃逸面）", alias.name,
                    ))
        # from x.y import z
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            module = node.module
            root = module.split(".")[0]
            if module in ALLOWED_IMPORT_EXACT:
                continue
            if module in BLOCKED_IMPORT_EXACT or root in BLOCKED_IMPORT_ROOTS:
                violations.append(_violation(
                    node, "RS2001",
                    f"沙箱禁止从模块 '{module}' 导入（网络/进程/原生逃逸面）", module,
                ))
        elif isinstance(node, ast.Call):
            dotted = _dotted(node.func)
            if dotted in BLOCKED_BUILTINS:
                violations.append(_violation(
                    node, "RS2003", f"沙箱禁止调用内置函数 '{dotted}'", dotted,
                ))
            elif dotted and _is_blocked_call(dotted):
                violations.append(_violation(
                    node, "RS2002", f"沙箱禁止调用危险函数 '{dotted}'", dotted,
                ))

    violations.sort(key=lambda v: (v.line, v.col))
    return violations
