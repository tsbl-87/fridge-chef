"""进程内滑动窗口限流：登录/注册与 AI 调用的最小滥用防线。

单进程有效；多 worker 部署时应把同一个逻辑换成 Redis 或数据库实现。
"""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException

from app.config import settings


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._hits = 0

    def hit(self, key: str, *, limit: int, window_seconds: float) -> tuple[bool, float]:
        if limit <= 0:
            return True, 0.0
        now = self._clock()
        cutoff = now - window_seconds
        with self._lock:
            self._hits += 1
            if self._hits % 1024 == 0:
                long_ago = now - 86_400
                stale_keys = [
                    key for key, bucket in self._events.items()
                    if not bucket or bucket[-1] <= long_ago
                ]
                for key in stale_keys:
                    self._events.pop(key, None)
            bucket = self._events[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False, max(0.0, bucket[0] + window_seconds - now)
            bucket.append(now)
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._hits = 0


limiter = SlidingWindowLimiter()


def enforce_rate_limit(scope: str, identity: Any, *, limit: int, window_seconds: float) -> None:
    """超出限制时抛 429（带 Retry-After）；测试或显式关闭时直接放行。"""
    if not settings.rate_limit_enabled:
        return
    allowed, retry_after = limiter.hit(
        f"{scope}:{identity}", limit=limit, window_seconds=window_seconds
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="请求过于频繁，请稍后再试。",
            headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
        )


def client_identity(request: Any) -> str:
    host = getattr(getattr(request, "client", None), "host", None)
    return str(host or "unknown")


def enforce_ai_limits(user_id: int) -> None:
    enforce_rate_limit(
        "ai-minute",
        user_id,
        limit=settings.ai_rate_limit_per_minute,
        window_seconds=60,
    )
    enforce_rate_limit(
        "ai-day",
        user_id,
        limit=settings.ai_daily_request_limit,
        window_seconds=86_400,
    )
