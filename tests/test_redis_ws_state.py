"""可选：多 worker 共享语音 WS 状态（需 FRIDGECHEF_TEST_REDIS_URL 与 RATE_LIMIT_BACKEND=redis 场景）。"""

from __future__ import annotations

import os

import pytest

from app.config import settings
from app.routers import ws as ws_module
from app.services.rate_limit import configure_redis_limiter

REDIS_URL = os.environ.get("FRIDGECHEF_TEST_REDIS_URL", "")
pytestmark = pytest.mark.skipif(not REDIS_URL, reason="未设置 FRIDGECHEF_TEST_REDIS_URL（Redis 可选集成）")


def test_ws_slots_and_read_pending_are_shared_via_redis(monkeypatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_backend", "redis")
    monkeypatch.setattr(settings, "redis_url", REDIS_URL)
    configure_redis_limiter(None)
    ws_module.VOICE_WS_ACTIVE.clear()
    ws_module.VOICE_READ_STATE.clear()
    ws_module.VOICE_PENDING.clear()
    uid = 987654
    client = ws_module._redis_ws_client()
    assert client is not None
    try:
        for key in (
            f"fridgechef:voice:active:{uid}",
            f"fridgechef:voice:read:{uid}",
            f"fridgechef:voice:pending:{uid}",
        ):
            client.delete(key)
        assert [ws_module._ws_acquire_slot(uid) for _ in range(5)] == [True, True, True, True, False]
        # 模拟另一个 worker：本地计数清空，但 Redis 的计数仍限制第 5 个连接。
        ws_module.VOICE_WS_ACTIVE.clear()
        assert ws_module._ws_acquire_slot(uid) is False
        ws_module._ws_release_slot(uid)
        assert ws_module._ws_acquire_slot(uid) is True
        for _ in range(4):
            ws_module._ws_release_slot(uid)
        assert not client.exists(f"fridgechef:voice:active:{uid}")

        state = {"items": ["番茄炒蛋"], "index": 1, "title": "早餐"}
        ws_module._set_ws_read_state(uid, state)
        ws_module.VOICE_READ_STATE.clear()
        assert ws_module._get_ws_read_state(uid) == state
        ws_module._set_ws_pending(uid, {"text": "今天还能吃多少"})
        ws_module.VOICE_PENDING.clear()
        assert ws_module._get_ws_pending(uid) == {"text": "今天还能吃多少"}
        ws_module._clear_ws_pending(uid)
        ws_module.VOICE_PENDING.clear()
        assert ws_module._get_ws_pending(uid) is None
        assert client.ttl(f"fridgechef:voice:read:{uid}") > 0
    finally:
        for key in (
            f"fridgechef:voice:active:{uid}",
            f"fridgechef:voice:read:{uid}",
            f"fridgechef:voice:pending:{uid}",
        ):
            client.delete(key)
        configure_redis_limiter(None)
        ws_module.VOICE_WS_ACTIVE.clear()
        ws_module.VOICE_READ_STATE.clear()
        ws_module.VOICE_PENDING.clear()
