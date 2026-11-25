"""代码执行沙箱 MCP Server 入口（MCP 2.x MCPServer，stdio）。

启动：
    python -m mcp_servers.sandbox.server
配置：ROBO_SANDBOX_BACKEND（local|docker，默认 local）、ROBO_SANDBOX_TIMEOUT_SEC。
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from mcp_servers.sandbox.service import SandboxService

TOOL_NAMES = (
    "run_python",
    "lint_python",
    "list_artifacts",
    "env_snapshot",
    "list_backends",
)


def create_server(service: SandboxService) -> MCPServer:
    mcp = MCPServer(
        name="robo-sandbox",
        version="0.1.0",
        description="RoboScientist 代码执行沙箱：AST 静态门禁 + audit hook 运行时拦截 + 资源限额，默认禁网。",
    )

    @mcp.tool()
    async def run_python(
        source: str,
        timeout_sec: int | None = None,
        memory_mb: int | None = None,
        cpu_count: int | None = None,
        stdin_data: str = "",
        env_vars: dict[str, str] | None = None,
        backend: str | None = None,
    ) -> dict:
        """在受限沙箱执行 Python；返回状态/退出码/stdout/stderr/产物清单/环境快照。"""
        result = await service.run(
            source,
            stdin_data=stdin_data,
            timeout_sec=timeout_sec,
            memory_mb=memory_mb,
            cpu_count=cpu_count,
            env_vars=env_vars,
            backend=backend,
        )
        return result.model_dump()

    @mcp.tool()
    def lint_python(source: str) -> dict:
        """静态安全检查（不执行）：返回违规行号/错误码/说明，空列表表示通过。"""
        violations = service.lint(source)
        return {"ok": not violations, "violations": [v.model_dump() for v in violations]}

    @mcp.tool()
    def list_artifacts(run_id: str) -> list[dict]:
        """列出某次 run 工作目录内的产物文件（相对路径/大小/sha256）。"""
        workdir = service.work_root / run_id
        if not workdir.exists():
            return []
        from mcp_servers.sandbox.backends.base import collect_artifacts

        return [a.model_dump() for a in collect_artifacts(
            workdir, exclude={"agent_script.py", ".robo_runner.py"}
        )]

    @mcp.tool()
    def env_snapshot(backend: str | None = None) -> dict:
        """环境快照（Python 版本/平台/科学包版本/资源限额，可复现性证据）。"""
        return service.env_snapshot(backend).model_dump()

    @mcp.tool()
    async def list_backends() -> dict:
        """探测各后端可用性（local/docker）。"""
        return await service.list_backends()

    return mcp


def main() -> None:
    service = SandboxService()
    server = create_server(service)
    server.run("stdio")


if __name__ == "__main__":
    main()
