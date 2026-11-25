"""Unpaywall（https://api.unpaywall.org）：按 DOI 解析合法开放 PDF。"""

from __future__ import annotations

from typing import Any

from mcp_servers.literature.http import LiteratureHTTPClient


class UnpaywallError(RuntimeError):
    pass


def parse_oa_location(payload: dict[str, Any]) -> dict[str, Any]:
    """从 Unpaywall 响应中选最佳 OA PDF 位置。"""
    best = payload.get("best_oa_location")
    locations = payload.get("oa_locations") or []
    if best is None and locations:
        best = locations[0]
    if not best:
        return {"is_oa": bool(payload.get("is_oa")), "pdf_url": None, "landing_url": None}
    return {
        "is_oa": bool(payload.get("is_oa")),
        "pdf_url": best.get("url_for_pdf") or best.get("url"),
        "landing_url": best.get("url") or best.get("url_for_landing_page"),
        "host_type": best.get("host_type"),
        "license": best.get("license"),
        "version": best.get("version"),
    }


async def resolve_open_pdf(
    client: LiteratureHTTPClient,
    doi: str,
    *,
    email: str,
) -> dict[str, Any]:
    if not email:
        raise UnpaywallError("Unpaywall 需要 email（配置 UNPAYWALL_EMAIL）")
    url = f"https://api.unpaywall.org/v2/{doi}"
    payload = await client.get_json(url, params={"email": email})
    if isinstance(payload, dict) and payload.get("errors"):
        raise UnpaywallError(str(payload["errors"]))
    return parse_oa_location(payload if isinstance(payload, dict) else {})
