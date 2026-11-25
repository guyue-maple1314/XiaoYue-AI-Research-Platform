"""PDF 下载/校验/归档测试（MockTransport，无外网）。"""

from __future__ import annotations

import hashlib

import httpx
import pytest

from mcp_servers.literature.http import LiteratureHTTPClient
from mcp_servers.literature.pdf import PDFDownloadError, download_pdf


def _client(handler) -> LiteratureHTTPClient:
    transport = httpx.MockTransport(handler)
    return LiteratureHTTPClient(
        "test-agent", client=httpx.AsyncClient(transport=transport, follow_redirects=True)
    )


async def test_download_pdf_success(tmp_path):
    payload = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\n"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload,
                              headers={"content-type": "application/pdf"})

    client = _client(handler)
    result = await download_pdf(client, "https://arxiv.org/pdf/1707.06347",
                                "arxiv:1707.06347", tmp_path)
    assert result["num_bytes"] == len(payload)
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    assert result["path"].endswith("arxiv_1707.06347.pdf")
    assert (tmp_path / "arxiv_1707.06347.pdf").read_bytes() == payload
    assert not (tmp_path / "arxiv_1707.06347.pdf.tmp").exists()
    await client.aclose()


async def test_download_rejects_non_pdf(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>paywall login page</html>",
                              headers={"content-type": "text/html"})

    client = _client(handler)
    with pytest.raises(PDFDownloadError, match="魔数"):
        await download_pdf(client, "https://example.com/x.pdf", "doi:10.1/x", tmp_path)
    assert list(tmp_path.glob("*.pdf")) == []
    await client.aclose()


async def test_download_rejects_oversized(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"%PDF" + b"0" * (51 * 1024 * 1024))

    client = _client(handler)
    with pytest.raises(PDFDownloadError, match="上限"):
        await download_pdf(client, "https://example.com/big.pdf", "arxiv:big", tmp_path)
    await client.aclose()
