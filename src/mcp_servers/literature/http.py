"""文献源 HTTP 传输层：统一 UA/超时/重试（解析函数保持纯函数，便于离线契约测试）。"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

_RETRY_STATUS = {429, 500, 502, 503, 504}
#: 无 Key 的 Semantic Scholar 429 是共享池限流，重试无意义（只会白等 1.5s+）
_NO_429_RETRY_HOSTS = ("semanticscholar.org",)


class LiteratureHTTPClient:
    def __init__(
        self,
        user_agent: str,
        *,
        timeout: float = 20.0,
        max_attempts: int = 2,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_client = client is None
        self.client = client or httpx.AsyncClient(
            timeout=timeout,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            follow_redirects=True,
        )
        self.max_attempts = max_attempts

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        resp = await self._get(url, params=params, headers=headers)
        return resp.json()

    async def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        resp = await self._get(url, params=params, headers=headers)
        return resp.text

    async def get_bytes(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> bytes:
        resp = await self._get(url, params=params, headers=headers)
        return resp.content

    async def _get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None,
        headers: dict[str, str] | None,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        skip_429_retry = any(host in url for host in _NO_429_RETRY_HOSTS)
        for attempt in range(1, self.max_attempts + 1):
            try:
                resp = await self.client.get(url, params=params, headers=headers)
                if resp.status_code == 429 and skip_429_retry:
                    # 该主机的 429 直接交给上层做友好降级，避免 1.5s 无谓退避
                    resp.raise_for_status()
                if resp.status_code in _RETRY_STATUS and attempt < self.max_attempts:
                    await asyncio.sleep(1.5 * attempt)
                    continue
                resp.raise_for_status()
                return resp
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt == self.max_attempts:
                    raise
                await asyncio.sleep(1.0 * attempt)
        raise RuntimeError(f"unreachable: {last_exc}")  # pragma: no cover

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()
