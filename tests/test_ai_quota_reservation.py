"""T-187：AI token 预算原子预留（并发生效）、TTL 过期与释放。"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import settings
from app.models import AIQuotaReservation, User
from app.services.ai_usage import release_ai_reservation, reserve_ai_token_budget


def _engine_with_user(tmp_path):
    path = (tmp_path / "quota.db").as_posix()
    engine = create_engine(
        "sqlite:///" + path,
        connect_args={"check_same_thread": False, "timeout": 20},
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="quota-user", password_hash="not-used")
        session.add(user)
        session.commit()
        session.refresh(user)
        return engine, int(user.id or 0)


def test_reservation_blocks_second_request_and_release_restores_room(tmp_path, monkeypatch) -> None:
    engine, user_id = _engine_with_user(tmp_path)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 100)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 1000)
    monkeypatch.setattr(settings, "ai_request_token_reserve", 100)
    monkeypatch.setattr(settings, "ai_reservation_ttl_seconds", 60)
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    first = reserve_ai_token_budget(engine, user_id, now=now)
    assert first["reserved_tokens"] == 100
    assert first["reservation_id"]
    with pytest.raises(HTTPException) as blocked:
        reserve_ai_token_budget(engine, user_id, now=now)
    assert blocked.value.status_code == 429
    assert "预占" in blocked.value.detail

    release_ai_reservation(engine, first["reservation_id"])
    with Session(engine) as session:
        assert session.exec(select(AIQuotaReservation)).all() == []
    second = reserve_ai_token_budget(engine, user_id, now=now)
    assert second["reserved_tokens"] == 100
    release_ai_reservation(engine, second["reservation_id"])
    engine.dispose()


def test_concurrent_reservations_only_let_one_request_through(tmp_path, monkeypatch) -> None:
    engine, user_id = _engine_with_user(tmp_path)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 100)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 1000)
    monkeypatch.setattr(settings, "ai_request_token_reserve", 100)
    monkeypatch.setattr(settings, "ai_reservation_ttl_seconds", 60)
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    barrier = threading.Barrier(6)

    def reserve_once() -> str:
        barrier.wait()
        try:
            result = reserve_ai_token_budget(engine, user_id, now=now)
            return "ok:" + str(result["reserved_tokens"])
        except HTTPException as exc:
            return "http:" + str(exc.status_code)

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(lambda _: reserve_once(), range(6)))
    assert outcomes.count("ok:100") == 1
    assert outcomes.count("http:429") == 5
    with Session(engine) as session:
        rows = session.exec(select(AIQuotaReservation)).all()
        assert len(rows) == 1 and rows[0].tokens == 100
    engine.dispose()


def test_expired_reservation_is_ignored_and_cleaned(tmp_path, monkeypatch) -> None:
    engine, user_id = _engine_with_user(tmp_path)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 100)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 1000)
    monkeypatch.setattr(settings, "ai_request_token_reserve", 100)
    monkeypatch.setattr(settings, "ai_reservation_ttl_seconds", 60)
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    old = reserve_ai_token_budget(engine, user_id, now=now)
    with Session(engine) as session:
        row = session.get(AIQuotaReservation, old["reservation_id"])
        assert row is not None
        row.expires_at = now - timedelta(seconds=1)
        session.add(row)
        session.commit()
    newer = reserve_ai_token_budget(engine, user_id, now=now)
    assert newer["reserved_tokens"] == 100
    with Session(engine) as session:
        rows = session.exec(select(AIQuotaReservation)).all()
        assert [row.id for row in rows] == [newer["reservation_id"]]
    engine.dispose()
