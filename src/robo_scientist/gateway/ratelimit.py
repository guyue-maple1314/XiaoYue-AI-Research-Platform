"""异步令牌桶限流器：默认按书生 API 的 30 次/分钟节流。"""

from __future__ import annotations

import asyncio
import time


class TokenBucket:
    """固定容量、匀速补充的令牌桶。

    - capacity：桶容量（突发上限）
    - refill_per_second：每秒补充令牌数（rpm / 60）
    """

    def __init__(self, rpm: int, capacity: int | None = None) -> None:
        if rpm <= 0:
            raise ValueError("rpm must be positive")
        self.rpm = rpm
        self.capacity = float(capacity if capacity is not None else rpm)
        self._tokens = self.capacity
        self._refill_per_second = rpm / 60.0
        self._updated_at = time.monotonic()
        self._lock = asyncio.Lock()

    def update_rpm(self, rpm: int) -> None:
        """运行期调整限流（提额后调大）。"""
        self.rpm = rpm
        self.capacity = float(rpm)
        self._refill_per_second = rpm / 60.0

    def _refill(self, now: float) -> None:
        elapsed = now - self._updated_at
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self._refill_per_second)
            self._updated_at = now

    async def acquire(self) -> float:
        """获取一个令牌；返回实际等待秒数。"""

        waited = 0.0
        async with self._lock:
            while True:
                now = time.monotonic()
                self._refill(now)
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return waited
                deficit = 1.0 - self._tokens
                wait_for = deficit / self._refill_per_second
                await asyncio.sleep(wait_for)
                waited += wait_for

    def available(self) -> float:
        """当前可用令牌数（测试/监控用）。"""
        self._refill(time.monotonic())
        return self._tokens
