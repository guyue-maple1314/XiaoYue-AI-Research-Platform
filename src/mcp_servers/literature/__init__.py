"""文献检索 MCP Server：arXiv / Semantic Scholar / Crossref / Unpaywall + 本地文献库。"""

from mcp_servers.literature.schemas import LiteraturePaper
from mcp_servers.literature.service import LiteratureService

__all__ = ["LiteraturePaper", "LiteratureService"]
