"""P1-1：SQLite 共享限流（跨引擎实例 / 并发 / 回退）回归。"""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, select

from app.config import settings
from app.database import get_session, make_engine
from app.main import app
from app.models import RateLimitBucket
from app.services.rate_limit import (
    DatabaseFixedWindowLimiter,
    configure_rate_limit_engine,
    limiter,
)
from data.seed import seed_recipes


def _file_engine(tmp_path, name: str = "shared.db"):
    engine = make_engine(f"sqlite:///{(tmp_path / name).as_posix()}")
    SQLModel.metadata.create_all(engine)
    return engine


def test_database_limiter_shared_across_two_instances(tmp_path) -> None:
    engine_a = _file_engine(tmp_path)
    engine_b = _file_engine(tmp_path)
    clock = lambda: 1_700_000_000.0  # noqa: E731
    limiter_a = DatabaseFixedWindowLimiter(lambda: engine_a, clock=clock)
    limiter_b = DatabaseFixedWindowLimiter(lambda: engine_b, clock=clock)
    results = [
        (limiter_a if i % 2 == 0 else limiter_b).hit(
            "ai-minute:7", limit=3, window_seconds=60
        )[0]
        for i in range(6)
    ]
    assert results == [True, True, True, False, False, False]
    # 另一个连接直接读同一窗口计数：两个实例共享同一个桶。
    with Session(engine_b) as session:
        bucket = session.exec(select(RateLimitBucket)).one()
    assert bucket.count == 6


def test_database_limiter_window_rolls_over(tmp_path) -> None:
    engine = _file_engine(tmp_path)
    now = [1_700_000_000.0]
    limiter = DatabaseFixedWindowLimiter(lambda: engine, clock=lambda: now[0])
    assert limiter.hit("k", limit=1, window_seconds=60)[0] is True
    blocked, retry_after = limiter.hit("k", limit=1, window_seconds=60)
    assert blocked is False
    assert 0 < retry_after <= 60
    now[0] += 60
    assert limiter.hit("k", limit=1, window_seconds=60)[0] is True


def test_database_limiter_is_atomic_under_concurrency(tmp_path) -> None:
    engine = _file_engine(tmp_path, "concurrent.db")
    limiter = DatabaseFixedWindowLimiter(
        lambda: engine, clock=lambda: 1_700_000_000.0
    )

    def attempt(_: int) -> bool:
        return limiter.hit("chat:1", limit=10, window_seconds=60)[0]

    with ThreadPoolExecutor(max_workers=12) as pool:
        allowed = sum(1 for ok in pool.map(attempt, range(30)) if ok)
    assert allowed == 10


def test_facade_uses_database_backend_and_can_switch_to_memory(tmp_path, monkeypatch) -> None:
    engine = _file_engine(tmp_path)
    configure_rate_limit_engine(engine)
    try:
        limiter.reset()
        assert settings.rate_limit_backend == "database"
        assert limiter.hit("scope:1", limit=1, window_seconds=60)[0] is True
        with Session(engine) as session:
            assert len(session.exec(select(RateLimitBucket)).all()) == 1

        monkeypatch.setattr(settings, "rate_limit_backend", "memory")
        limiter.reset()
        assert limiter.hit("scope:1", limit=1, window_seconds=60)[0] is True
        assert limiter.hit("scope:1", limit=1, window_seconds=60)[0] is False
        with Session(engine) as session:
            assert session.exec(select(RateLimitBucket)).all() == []
    finally:
        limiter.reset()
        configure_rate_limit_engine(None)


def test_database_error_falls_back_to_memory(monkeypatch) -> None:
    # 指向一个没有任何表的引擎：database 后端失败后退回进程内限流，而不是抛 500。
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    bare = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    configure_rate_limit_engine(bare)
    try:
        limiter.reset()
        assert limiter.hit("fallback:1", limit=1, window_seconds=60)[0] is True
        assert limiter.hit("fallback:1", limit=1, window_seconds=60)[0] is False
    finally:
        configure_rate_limit_engine(None)
        limiter.reset()


@pytest.fixture()
def shared_api(tmp_path, monkeypatch):
    engine = _file_engine(tmp_path, "api.db")
    with Session(engine) as session:
        seed_recipes(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 2)
    app.dependency_overrides[get_session] = override_get_session
    configure_rate_limit_engine(engine)
    try:
        with TestClient(app) as client:
            yield client, engine
    finally:
        try:
            limiter.reset()
        finally:
            configure_rate_limit_engine(None)
            app.dependency_overrides.clear()


def test_http_login_rate_limit_is_written_to_shared_table(shared_api) -> None:
    client, engine = shared_api
    registered = client.post(
        "/api/auth/register",
        json={"username": "共享限流用户", "password": "secret123"},
    )
    assert registered.status_code == 201
    for _ in range(2):
        assert client.post(
            "/api/auth/login",
            json={"username": "共享限流用户", "password": "wrong-pass"},
        ).status_code == 401
    blocked = client.post(
        "/api/auth/login",
        json={"username": "共享限流用户", "password": "wrong-pass"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    with Session(engine) as session:
        buckets = session.exec(select(RateLimitBucket)).all()
    assert any(bucket.key.startswith("auth-login:") and bucket.count == 3 for bucket in buckets)
