"""文献 MCP 测试公共 fixtures：以 MockTransport 录制响应驱动全链路，零外网。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.library import LiteratureLibrary
from mcp_servers.literature.service import LiteratureService
from robo_scientist.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"
PDF_BYTES = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\nrecorded minimal pdf payload\n"


def _router(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "export.arxiv.org" in url:
        return httpx.Response(
            200,
            text=(FIXTURES / "arxiv_sample.xml").read_text(encoding="utf-8"),
            headers={"content-type": "application/atom+xml"},
        )
    if "semanticscholar.org" in url:
        return httpx.Response(
            200,
            json=json.loads((FIXTURES / "s2_sample.json").read_text(encoding="utf-8")),
        )
    if "crossref.org" in url:
        return httpx.Response(
            200,
            json=json.loads((FIXTURES / "crossref_sample.json").read_text(encoding="utf-8")),
        )
    if "unpaywall.org" in url:
        return httpx.Response(
            200,
            json=json.loads((FIXTURES / "unpaywall_sample.json").read_text(encoding="utf-8")),
        )
    if "/pdf" in url:
        return httpx.Response(200, content=PDF_BYTES,
                              headers={"content-type": "application/pdf"})
    return httpx.Response(404, text=f"unmocked url: {url}")


@pytest.fixture
def lit_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        intern_api_key="test-key",
        robo_data_dir=tmp_path,
        unpaywall_email="team@example.com",
    )


@pytest.fixture
def lit_service(lit_settings: Settings) -> LiteratureService:
    http = LiteratureHTTPClient(
        "test-agent",
        max_attempts=1,
        client=httpx.AsyncClient(transport=httpx.MockTransport(_router),
                                 follow_redirects=True),
    )
    service = LiteratureService(
        lit_settings,
        http=http,
        library=LiteratureLibrary(lit_settings.robo_data_dir / "library.sqlite3"),
    )
    yield service
