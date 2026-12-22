"""周计划跨进程 Redis 缓存（可选真实 Redis）与故障降级。

设置 FRIDGECHEF_TEST_REDIS_URL 时真实读写 Redis；未设置时只跑内存故障注入部分。
"""

from __future__ import annotations

import os

import pytest
import redis
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app.config import settings
from app.database import init_db
from app.models import User
from app.services import fitness_plan as fp
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes

REDIS_URL = os.environ.get("FRIDGECHEF_TEST_REDIS_URL", "")
PREFIX = "fridgechef:plan:week:*"


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _user(session: Session, name: str, **overrides) -> User:
    fields = {
        "sex": "female", "age": 25, "height_cm": 165, "weight_kg": 60,
        "activity_level": "active", "goal": "lose_fat", "profile_direction": "fitness",
        "fitness_goals": ["lose_fat"], "training_days_per_week": 4,
    }
    fields.update(overrides)
    user = User(username=name, password_hash="x", **fields)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _clear_keys(client: redis.Redis) -> None:
    keys = list(client.scan_iter(match=PREFIX, count=200))
    if keys:
        client.delete(*keys)


@pytest.mark.skipif(not REDIS_URL, reason="未设置 FRIDGECHEF_TEST_REDIS_URL（Redis 可选集成）")
def test_weekly_plan_is_shared_via_redis_and_survives_local_cache_clear(db, monkeypatch) -> None:
    monkeypatch.setattr(settings, "meal_plan_cache_backend", "redis")
    monkeypatch.setattr(settings, "redis_url", REDIS_URL)
    client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    fp._MEAL_PLAN_REDIS_CLIENT = None
    fp._MEAL_PLAN_REDIS_URL = None
    fp._WEEKLY_PLAN_CACHE.clear()
    fp._WEEKLY_FAST_CACHE.clear()
    _clear_keys(client)
    try:
        user = _user(db, "redis_cache_worker")
        calls = {"n": 0}
        original = fp.build_fitness_meal_plan

        def counted_build(*args, **kwargs):
            calls["n"] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(fp, "build_fitness_meal_plan", counted_build)
        first = fp.build_weekly_meal_plan(db, user)
        assert calls["n"] > 0
        info = fp._weekly_plan_cache_info()
        assert info["backend"] == "redis" and info["stats"]["redis_writes"] == 1

        # 模拟另一个 worker：本进程内存被清空，但 Redis 里仍有一份。
        fp._WEEKLY_PLAN_CACHE.clear()
        fp._WEEKLY_FAST_CACHE.clear()
        calls["n"] = 0
        second = fp.build_weekly_meal_plan(db, user)
        assert calls["n"] == 0, "第二个 worker 应命中 Redis，而不是重新求解"
        assert second == first and second is not first
        info = fp._weekly_plan_cache_info()
        assert info["entries"] == 1 and info["stats"]["redis_hits"] == 1
        keys = list(client.scan_iter(match=PREFIX, count=200))
        assert len(keys) == 1 and keys[0].startswith("fridgechef:plan:week:")
        assert 0 < client.ttl(keys[0]) <= 120
        # 缓存返回值必须与 Redis 隔离，修改返回值不能污染共享缓存。
        second["days"].clear()
        fp._WEEKLY_PLAN_CACHE.clear()
        fp._WEEKLY_FAST_CACHE.clear()
        third = fp.build_weekly_meal_plan(db, user)
        assert third == first
        # 档案变化会改变键，旧 Redis 项不能命中。
        user.weight_kg = 61
        db.add(user)
        db.commit()
        db.refresh(user)
        fp._WEEKLY_PLAN_CACHE.clear()
        fp._WEEKLY_FAST_CACHE.clear()
        calls["n"] = 0
        fp.build_weekly_meal_plan(db, user)
        assert calls["n"] > 0
    finally:
        _clear_keys(client)
        fp._WEEKLY_PLAN_CACHE.clear()
        fp._WEEKLY_FAST_CACHE.clear()
        for key in fp._PLAN_CACHE_STATS:
            fp._PLAN_CACHE_STATS[key] = 0
        client.close()
        fp._MEAL_PLAN_REDIS_CLIENT = None
        fp._MEAL_PLAN_REDIS_URL = None


class _BrokenRedis:
    def scan_iter(self, *args, **kwargs):
        raise RuntimeError("redis offline")

    def get(self, *args, **kwargs):
        raise RuntimeError("redis offline")

    def set(self, *args, **kwargs):
        raise RuntimeError("redis offline")


def test_redis_failure_falls_back_to_local_memory_without_breaking_plan(db, monkeypatch) -> None:
    fp.configure_meal_plan_redis(_BrokenRedis())
    fp.clear_meal_plan_cache()
    try:
        user = _user(db, "redis_down_fallback")
        calls = {"n": 0}
        original = fp.build_fitness_meal_plan

        def counted_build(*args, **kwargs):
            calls["n"] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(fp, "build_fitness_meal_plan", counted_build)
        first = fp.build_weekly_meal_plan(db, user)
        assert calls["n"] > 0
        info = fp._weekly_plan_cache_info()
        assert info["stats"]["redis_errors"] >= 3 and info["entries"] == 1
        calls_after_first = calls["n"]
        second = fp.build_weekly_meal_plan(db, user)
        assert second == first and calls["n"] == calls_after_first
        third = fp.build_weekly_meal_plan(db, user)
        assert third == first and calls["n"] == calls_after_first
        assert info["stats"]["memory_hits"] == 0 and fp._PLAN_CACHE_STATS["memory_hits"] == 2
    finally:
        fp.configure_meal_plan_redis(None)
        fp._WEEKLY_PLAN_CACHE.clear()
        fp._WEEKLY_FAST_CACHE.clear()
        for key in fp._PLAN_CACHE_STATS:
            fp._PLAN_CACHE_STATS[key] = 0
