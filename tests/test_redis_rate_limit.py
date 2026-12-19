"""T-125：可选 Redis 共享限流后端（需 FRIDGECHEF_TEST_REDIS_URL 指向可清空的 Redis 测试库）。

未设置环境变量时整个模块跳过，不影响 SQLite/PostgreSQL 默认测试。
"""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings
from app.database import get_session
from app.main import app
from app.services import rate_limit as rate_limit_module
from app.services.rate_limit import (
    RedisFixedWindowLimiter,
    configure_redis_limiter,
    get_redis_limiter,
    limiter,
    set_rate_limit_clock,
)
from data.seed import seed_recipes

REDIS_URL = os.environ.get("FRIDGECHEF_TEST_REDIS_URL", "")
pytestmark = pytest.mark.skipif(
    not REDIS_URL,
    reason="未设置 FRIDGECHEF_TEST_REDIS_URL（Redis 可选集成）",
)


def _clear(prefix: str = "fridgechef:rl:*") -> None:
    client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    try:
        keys = list(client.scan_iter(match=prefix, count=500))
        if keys:
            client.delete(*keys)
    finally:
        client.close()


@pytest.fixture(autouse=True)
def _clean_redis_and_limiter() -> Generator:
    _clear()
    configure_redis_limiter(None)
    try:
        yield
    finally:
        _clear()
        configure_redis_limiter(None)
        set_rate_limit_clock(lambda: 1_700_000_000.0)


def test_redis_fixed_window_shared_across_clients_and_rolls_over() -> None:
    client_a = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    client_b = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    now = [1_700_000_000.0]
    limiter_a = RedisFixedWindowLimiter(client_a, clock=lambda: now[0])
    limiter_b = RedisFixedWindowLimiter(client_b, clock=lambda: now[0])
    try:
        results = [
            (limiter_a if i % 2 == 0 else limiter_b).hit(
                "ai-minute:7", limit=3, window_seconds=60
            )[0]
            for i in range(5)
        ]
        assert results == [True, True, True, False, False]
        blocked, retry_after = limiter_a.hit("ai-minute:7", limit=3, window_seconds=60)
        assert blocked is False and 0 < retry_after <= 60
        # 下一个窗口：计数重新开始。
        now[0] += 60
        assert limiter_b.hit("ai-minute:7", limit=3, window_seconds=60)[0] is True
        # reset 只清限流键。
        limiter_a.reset()
        assert list(client_b.scan_iter(match="fridgechef:rl:*")) == []
    finally:
        client_a.close()
        client_b.close()


def test_facade_uses_redis_when_configured(monkeypatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_backend", "redis")
    monkeypatch.setattr(settings, "redis_url", REDIS_URL)
    set_rate_limit_clock(lambda: 1_700_000_000.0)
    try:
        get_redis_limiter()  # 触发按 URL 懒建，并把冻结时钟装上
        set_rate_limit_clock(lambda: 1_700_000_000.0)
        results = [limiter.hit("redisfacade:1", limit=2, window_seconds=60)[0] for _ in range(3)]
        assert results == [True, True, False]
        client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        try:
            keys = list(client.scan_iter(match="fridgechef:rl:redisfacade:1:*"))
            assert len(keys) == 1
        finally:
            client.close()
    finally:
        limiter.reset()
        configure_redis_limiter(None)


def test_redis_failure_falls_back_to_memory(monkeypatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_backend", "redis")
    monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(settings, "redis_timeout_seconds", 0.2)
    configure_redis_limiter(None)
    try:
        assert limiter.hit("fallback:1", limit=1, window_seconds=60)[0] is True
        assert limiter.hit("fallback:1", limit=1, window_seconds=60)[0] is False
    finally:
        configure_redis_limiter(None)


def test_http_login_rate_limit_with_redis_backend(monkeypatch) -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 2)
    monkeypatch.setattr(settings, "rate_limit_backend", "redis")
    monkeypatch.setattr(settings, "redis_url", REDIS_URL)
    app.dependency_overrides[get_session] = override_get_session
    try:
        get_redis_limiter()
        set_rate_limit_clock(lambda: 1_700_000_000.0)
        with TestClient(app) as client:
            registered = client.post(
                "/api/auth/register",
                json={"username": "redis限流用户", "password": "secret123"},
            )
            assert registered.status_code == 201
            for _ in range(2):
                assert client.post(
                    "/api/auth/login",
                    json={"username": "redis限流用户", "password": "wrong-pass"},
                ).status_code == 401
            blocked = client.post(
                "/api/auth/login",
                json={"username": "redis限流用户", "password": "wrong-pass"},
            )
            assert blocked.status_code == 429
            assert int(blocked.headers["Retry-After"]) >= 1
        client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        try:
            assert list(client.scan_iter(match="fridgechef:rl:auth-login:*"))
        finally:
            client.close()
    finally:
        limiter.reset()
        configure_redis_limiter(None)
        app.dependency_overrides.clear()
        engine.dispose()
