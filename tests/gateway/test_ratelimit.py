"""令牌桶单元测试。"""

from __future__ import annotations

import asyncio
import time

import pytest

from robo_scientist.gateway.ratelimit import TokenBucket


async def test_bucket_burst_available() -> None:
    bucket = TokenBucket(rpm=600)  # 10 tokens/sec，容量 600
    for _ in range(10):
        await bucket.acquire()
    assert bucket.available() == pytest.approx(590.0, abs=1.0)


async def test_bucket_waits_when_empty() -> None:
    bucket = TokenBucket(rpm=120, capacity=1)  # 2 tokens/sec，初始 1
    await bucket.acquire()  # 立即拿到
    t0 = time.monotonic()
    await bucket.acquire()  # 需等 ~0.5s
    elapsed = time.monotonic() - t0
    assert 0.35 <= elapsed < 1.0


async def test_bucket_concurrent_serializes() -> None:
    bucket = TokenBucket(rpm=600)
    t0 = time.monotonic()
    await asyncio.gather(*[bucket.acquire() for _ in range(20)])
    # 20 个令牌在容量内应瞬间拿完
    assert time.monotonic() - t0 < 0.5


def test_bucket_invalid_rpm() -> None:
    with pytest.raises(ValueError):
        TokenBucket(rpm=0)


async def test_update_rpm() -> None:
    bucket = TokenBucket(rpm=60)
    bucket.update_rpm(600)
    assert bucket.rpm == 600
