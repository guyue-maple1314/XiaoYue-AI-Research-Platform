"""TR-4.2 MCP 工具发现与经 MCP 协议的端到端调用。"""

from __future__ import annotations

from mcp_servers.literature.server import TOOL_NAMES, create_server
from mcp_servers.literature.service import LiteratureService


async def test_all_tools_discoverable(lit_service: LiteratureService):
    mcp = create_server(lit_service)
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    assert set(TOOL_NAMES) <= names
    # 工具元数据完整（描述 + 参数 schema）
    by_name = {t.name: t for t in tools}
    for name in TOOL_NAMES:
        tool = by_name[name]
        assert tool.description
        assert tool.input_schema is not None
        assert tool.input_schema.get("type") == "object"


async def test_call_tool_side_effects(lit_service: LiteratureService):
    mcp = create_server(lit_service)
    # 检索入库（经 MCP 协议层，而非直接调 service）
    await mcp.call_tool("search_arxiv", {"query": "proximal policy optimization"})
    assert lit_service.get_paper("arxiv:1707.06347") is not None

    # 标签/状态工具的副作用落库
    await mcp.call_tool("set_tag", {"paper_id": "arxiv:1707.06347", "tag": "core"})
    await mcp.call_tool(
        "set_reading_status",
        {"paper_id": "arxiv:1707.06347", "status": "read", "note": "done"},
    )
    tagged = lit_service.list_library(tag="core", status="read")
    assert [p.paper_id for p in tagged] == ["arxiv:1707.06347"]
