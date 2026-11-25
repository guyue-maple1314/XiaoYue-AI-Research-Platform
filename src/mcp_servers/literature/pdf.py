"""开放获取 PDF 下载与归档（含 %PDF 魔数校验、大小限制、sha256）。"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from mcp_servers.literature.http import LiteratureHTTPClient

MAX_PDF_BYTES = 50 * 1024 * 1024
_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(paper_id: str) -> str:
    name = _SAFE_RE.sub("_", paper_id).strip("_")
    return (name or "paper") + ".pdf"


class PDFDownloadError(RuntimeError):
    pass


async def download_pdf(
    client: LiteratureHTTPClient,
    url: str,
    paper_id: str,
    out_dir: str | Path,
) -> dict:
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / safe_filename(paper_id)

    data = await client.get_bytes(url)
    if not data.startswith(b"%PDF"):
        raise PDFDownloadError(f"返回内容不是 PDF（魔数不匹配）: {url}")
    if len(data) > MAX_PDF_BYTES:
        raise PDFDownloadError(f"PDF 超过 {MAX_PDF_BYTES // 1024 // 1024}MB 上限: {len(data)} bytes")

    # 防半写：先写临时文件再原子替换
    tmp = dest.with_suffix(".pdf.tmp")
    tmp.write_bytes(data)
    tmp.replace(dest)

    sha = hashlib.sha256(data).hexdigest()
    return {"path": str(dest), "sha256": sha, "num_bytes": len(data)}
