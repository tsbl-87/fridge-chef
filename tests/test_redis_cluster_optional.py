"""T-135 Redis Cluster 可选验收：需 FRIDGECHEF_TEST_REDIS_CLUSTER_URL 指向 3 节点集群种子。

未设置环境变量时整个模块跳过。
"""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest

from app.config import settings
from app.services.rate_limit import (
    configure_redis_limiter,
    get_redis_limiter,
    limiter,
    set_rate_limit_clock,
)

CLUSTER_URL = os.environ.get("FRIDGECHEF_TEST_REDIS_CLUSTER_URL", "")
pytestmark = pytest.mark.skipif(
    not CLUSTER_URL,
    reason="未设置 FRIDGECHEF_TEST_REDIS_CLUSTER_URL（Redis Cluster 可选集成）",
)


@pytest.fixture(autouse=True)
def _cleanup() -> Generator:
    configure_redis_limiter(None)
    try:
        yield
    finally:
        try:
            get_redis_limiter().reset()
        except Exception:  # noqa: BLE001
            pass
        configure_redis_limiter(None)
        set_rate_limit_clock(lambda: 1_700_000_000.0)


def _enable_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_backend", "redis")
    monkeypatch.setattr(settings, "redis_url", CLUSTER_URL)
    monkeypatch.setattr(settings, "redis_cluster", True)


def test_cluster_facade_limit_and_reset(monkeypatch) -> None:
    _enable_cluster(monkeypatch)
    get_redis_limiter()
    set_rate_limit_clock(lambda: 1_700_000_000.0)
    assert limiter.hit("cluster:user:42", limit=2, window_seconds=60)[0] is True
    assert limiter.hit("cluster:user:42", limit=2, window_seconds=60)[0] is True
    assert limiter.hit("cluster:user:42", limit=2, window_seconds=60)[0] is False
    limiter.reset()
    assert limiter.hit("cluster:other", limit=1, window_seconds=60)[0] is True
    assert limiter.hit("cluster:other", limit=1, window_seconds=60)[0] is False


def test_cluster_routes_many_keys_across_slots(monkeypatch) -> None:
    _enable_cluster(monkeypatch)
    get_redis_limiter()
    set_rate_limit_clock(lambda: 1_700_000_000.0)
    first = [limiter.hit(f"cluster:route:{i}", limit=1, window_seconds=60)[0] for i in range(30)]
    second = [limiter.hit(f"cluster:route:{i}", limit=1, window_seconds=60)[0] for i in range(30)]
    assert first == [True] * 30
    assert second == [False] * 30
    limiter.reset()
