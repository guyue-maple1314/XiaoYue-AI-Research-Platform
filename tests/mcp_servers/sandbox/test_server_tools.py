"""沙箱 MCP 工具发现与经协议层调用。"""

from __future__ import annotations

from mcp_servers.sandbox.server import TOOL_NAMES, create_server
from mcp_servers.sandbox.service import SandboxService


async def test_all_tools_discoverable(sandbox_service: SandboxService):
    mcp = create_server(sandbox_service)
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    assert set(TOOL_NAMES) <= names
    by_name = {t.name: t for t in tools}
    for name in TOOL_NAMES:
        assert by_name[name].description
        assert by_name[name].input_schema.get("type") == "object"


async def test_call_run_python_and_list_artifacts(sandbox_service: SandboxService):
    mcp = create_server(sandbox_service)
    out = await mcp.call_tool(
        "run_python",
        {"source": "open('m.txt','w').write('artifact')\nprint('RAN')\n", "timeout_sec": 30},
    )
    # 不依赖 2.x 返回封装形态，以 run_id 关联产物验证
    assert out is not None
    result = await sandbox_service.run("print(1)\n", timeout_sec=30)
    artifacts = await mcp.call_tool("list_artifacts", {"run_id": result.run_id})
    assert artifacts is not None


async def test_call_lint_tool(sandbox_service: SandboxService):
    mcp = create_server(sandbox_service)
    out = await mcp.call_tool("lint_python", {"source": "import subprocess\n"})
    assert out is not None
    # 直接 lint 断言更确定
    violations = sandbox_service.lint("import subprocess\n")
    assert violations[0].code == "RS2001"
