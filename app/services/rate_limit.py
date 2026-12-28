"""限流：默认 SQLite/PostgreSQL 共享固定窗口，可选 Redis 或进程内滑动窗口。

- database 后端：每个请求对 rate_limit_bucket 做一次原子 UPSERT；
  窗口按 Unix epoch 对齐，跨 worker 共享，进程重启后计数仍在。
  固定窗口在窗口边界最多允许 2× 限额的短暂突发，这是换取低成本的取舍。
- redis 后端（RATE_LIMIT_BACKEND=redis）：Lua 原子 INCR+PEXPIRE，跨主机/跨 worker 共享；
  适合多实例部署。
- memory 后端：原进程内滑动窗口，适合单进程或测试。
- 当前后端暂时不可用时记录日志并退回进程内限流，避免整站 500。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from functools import partial
from typing import Any

import anyio

try:
    import redis
except ImportError:  # 轻量部署沙箱不装 Redis 客户端：database / memory 后端照常可用
    class _RedisUnavailable:
        class RedisError(Exception):
            pass

        class Redis:
            @staticmethod
            def from_url(*_args, **_kwargs):
                raise RuntimeError("未安装 redis 客户端，RATE_LIMIT_BACKEND=redis 不可用")

    redis = _RedisUnavailable()  # type: ignore[assignment]

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import col

from app.config import settings

logger = logging.getLogger(__name__)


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


class DatabaseFixedWindowLimiter:
    """SQLite / PostgreSQL 共享固定窗口：原子 UPSERT 计数，多连接/多进程同一份。"""

    def __init__(
        self,
        engine_provider: Callable[[], Engine],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._engine_provider = engine_provider
        self._clock = clock

    def hit(self, key: str, *, limit: int, window_seconds: float) -> tuple[bool, float]:
        if limit <= 0:
            return True, 0.0
        from app.models import RateLimitBucket

        window = max(1, int(window_seconds))
        now = self._clock()
        window_id = int(now // window)
        bucket_key = f"{key}:{window_id}"
        expires_at = (window_id + 1) * window

        engine = self._engine_provider()
        dialect = engine.dialect.name
        insert_fn: Callable[..., Any]
        if dialect == "postgresql":
            insert_fn = postgresql_insert
        elif dialect == "sqlite":
            insert_fn = sqlite_insert
        else:
            raise RuntimeError(f"限流数据库后端不支持方言：{dialect}")
        statement = (
            insert_fn(RateLimitBucket)
            .values(key=bucket_key, count=1, expires_at=expires_at)
            .on_conflict_do_update(
                index_elements=["key"],
                set_={"count": col(RateLimitBucket.count) + 1, "expires_at": expires_at},
            )
        )
        with engine.begin() as conn:
            conn.execute(statement)
            count = conn.execute(
                select(col(RateLimitBucket.count)).where(col(RateLimitBucket.key) == bucket_key)
            ).scalar_one()
            if count == 1:
                # 顺手清掉一天前过期的桶，表不会无限增长。
                conn.execute(
                    delete(RateLimitBucket).where(col(RateLimitBucket.expires_at) < now - 86_400)
                )
        if count > limit:
            return False, max(0.0, expires_at - now)
        return True, 0.0

    def reset(self) -> None:
        from app.models import RateLimitBucket

        try:
            with self._engine_provider().begin() as conn:
                conn.execute(delete(RateLimitBucket))
        except SQLAlchemyError:
            logger.debug("rate_limit_bucket 尚未创建，跳过 reset", exc_info=True)


REDIS_FIXED_WINDOW_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
  redis.call('PEXPIRE', KEYS[1], ARGV[1])
end
local ttl = redis.call('PTTL', KEYS[1])
return {current, ttl}
"""


class RedisFixedWindowLimiter:
    """Redis 固定窗口：Lua 把 INCR + 首次 PEXPIRE + PTTL 放在一次原子调用里。"""

    PREFIX = "fridgechef:rl:"

    def __init__(self, client: Any, clock: Callable[[], float] = time.time) -> None:
        self._client = client
        self._clock = clock

    def hit(self, key: str, *, limit: int, window_seconds: float) -> tuple[bool, float]:
        if limit <= 0:
            return True, 0.0
        window = max(1, int(window_seconds))
        now = self._clock()
        window_id = int(now // window)
        redis_key = f"{self.PREFIX}{key}:{window_id}"
        ttl_ms = max(1000, int((window_id + 1) * window * 1000 - now * 1000))
        count, ttl = self._client.eval(
            REDIS_FIXED_WINDOW_LUA, 1, redis_key, ttl_ms
        )
        count = int(count)
        ttl_ms_actual = int(ttl or ttl_ms)
        if count > limit:
            return False, max(0.0, ttl_ms_actual / 1000.0)
        return True, 0.0

    def reset(self) -> None:
        try:
            keys = list(self._client.scan_iter(match=self.PREFIX + "*", count=500))
            # 逐 key 删除：Cluster 下多 key 跨 slot 的 DELETE 会被 CROSSSLOT 拒绝。
            for key in keys:
                self._client.delete(key)
        except redis.RedisError:
            logger.debug("Redis 限流 reset 失败（忽略）", exc_info=True)


_memory_limiter = SlidingWindowLimiter()
_shared_engine: Engine | None = None
_redis_limiter: RedisFixedWindowLimiter | None = None
_redis_limiter_url: str | None = None


def get_redis_limiter() -> RedisFixedWindowLimiter:
    """按 settings.redis_url 懒建（URL 变了会重建）；redis-py 的连接池线程安全。"""
    global _redis_limiter, _redis_limiter_url
    url = settings.redis_url
    if _redis_limiter is None or _redis_limiter_url != url:
        common = {
            "decode_responses": True,
            "socket_timeout": settings.redis_timeout_seconds,
            "socket_connect_timeout": settings.redis_timeout_seconds,
        }
        if settings.redis_cluster:
            from redis.cluster import RedisCluster

            # 单 key EVAL 走 key slot 路由；seed 节点自动发现整个 cluster。
            client: Any = RedisCluster.from_url(
                url, require_full_coverage=False, **common
            )
        else:
            client = redis.Redis.from_url(url, **common)
        _redis_limiter = RedisFixedWindowLimiter(client)
        _redis_limiter_url = url
    return _redis_limiter


def configure_redis_limiter(limiter_obj: RedisFixedWindowLimiter | None) -> None:
    """测试用：直接注入 Redis limiter（None 恢复按 URL 懒建）。"""
    global _redis_limiter, _redis_limiter_url
    _redis_limiter = limiter_obj
    _redis_limiter_url = None if limiter_obj is None else settings.redis_url


def configure_rate_limit_engine(engine: Engine | None) -> None:
    """测试/多库场景指定共享限流使用的引擎；None 恢复默认应用引擎。"""
    global _shared_engine
    _shared_engine = engine


def _resolve_rate_limit_engine() -> Engine:
    if _shared_engine is not None:
        return _shared_engine
    from app.database import engine as app_engine

    return app_engine


_database_limiter = DatabaseFixedWindowLimiter(_resolve_rate_limit_engine)


def set_rate_limit_clock(clock: Callable[[], float] | None = None) -> None:
    """测试用：固定共享固定窗口的时钟；None 恢复 time.time（避免跨窗口边界抖动）。"""
    current = clock or time.time
    _database_limiter._clock = current
    if _redis_limiter is not None:
        _redis_limiter._clock = current


class _LimiterFacade:
    """按配置选择后端；reset() 清空全部后端，测试无需关心当前后端。"""

    def hit(self, key: str, *, limit: int, window_seconds: float) -> tuple[bool, float]:
        backend = settings.rate_limit_backend
        if backend == "redis":
            try:
                return get_redis_limiter().hit(
                    key, limit=limit, window_seconds=window_seconds
                )
            except redis.RedisError:
                logger.exception("Redis 限流不可用，本进程退回内存限流")
        elif backend == "database":
            try:
                return _database_limiter.hit(
                    key, limit=limit, window_seconds=window_seconds
                )
            except SQLAlchemyError:
                logger.exception("共享限流数据库不可用，本进程退回内存限流")
        return _memory_limiter.hit(key, limit=limit, window_seconds=window_seconds)

    def reset(self) -> None:
        _memory_limiter.reset()
        _database_limiter.reset()
        if _redis_limiter is not None:
            _redis_limiter.reset()


limiter = _LimiterFacade()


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


async def enforce_rate_limit_async(
    scope: str, identity: Any, *, limit: int, window_seconds: float
) -> None:
    """异步路由用：把可能阻塞的限流计数（SQLite 写）放到工作线程。"""
    if not settings.rate_limit_enabled:
        return
    await anyio.to_thread.run_sync(
        partial(
            enforce_rate_limit,
            scope,
            identity,
            limit=limit,
            window_seconds=window_seconds,
        )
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


async def enforce_ai_limits_async(user_id: int) -> None:
    if not settings.rate_limit_enabled:
        return
    await anyio.to_thread.run_sync(enforce_ai_limits, user_id)
