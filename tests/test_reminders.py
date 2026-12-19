"""T-147 提醒：列表/到期/临期食材(≤2天)、创建、手动 done、调度扫描幂等。"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import PantryItem, Reminder
from app.services.scheduler import expiring_items, mark_due_reminders


@pytest.fixture()
def api() -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str = "提醒用户") -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def test_create_list_due_expiring_and_done(api) -> None:
    client, engine = api
    headers, user_id = _register(client)
    with Session(engine) as session:
        session.add_all(
            [
                PantryItem(user_id=user_id, name="明天到期", expires_at=date.today() + timedelta(days=1)),
                PantryItem(user_id=user_id, name="很远", expires_at=date.today() + timedelta(days=10)),
            ]
        )
        session.commit()
    past = client.post(
        "/api/reminders",
        headers=headers,
        json={"text": "该吃饭了", "remind_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat()},
    )
    assert past.status_code == 201, past.text
    future = client.post(
        "/api/reminders",
        headers=headers,
        json={"text": "未来提醒", "remind_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
    )
    assert future.status_code == 201

    listing = client.get("/api/reminders", headers=headers)
    assert listing.status_code == 200
    data = listing.json()
    assert len(data["reminders"]) == 2
    assert len(data["due"]) == 1 and data["due"][0]["text"] == "该吃饭了"
    names = {item["name"] for item in data["expiring"]}
    assert "明天到期" in names and "很远" not in names

    marked = client.post(f"/api/reminders/{past.json()['id']}/done", headers=headers)
    assert marked.status_code == 200 and marked.json()["sent"] is True
    assert client.get("/api/reminders", headers=headers).json()["due"] == []


def test_reminder_validation_and_auth(api) -> None:
    client, _ = api
    headers, _ = _register(client, "提醒校验用户")
    assert client.get("/api/reminders").status_code == 401
    now = datetime.now(UTC).isoformat()
    assert (
        client.post("/api/reminders", headers=headers, json={"text": "", "remind_at": now}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/reminders",
            headers=headers,
            json={"text": "关联不存在", "remind_at": now, "ingredient_id": 999999},
        ).status_code
        == 404
    )


def test_mark_due_reminders_is_idempotent(api) -> None:
    _, engine = api
    with Session(engine) as session:
        user_reminders = [
            Reminder(user_id=777, text="到点", remind_at=datetime(2026, 12, 19, 8, 0, tzinfo=UTC)),
            Reminder(user_id=777, text="未来", remind_at=datetime(2026, 12, 20, 8, 0, tzinfo=UTC)),
        ]
        session.add_all(user_reminders)
        session.commit()
        due = mark_due_reminders(session, now=datetime(2026, 12, 19, 9, 0, tzinfo=UTC))
        assert [row.text for row in due] == ["到点"]
        assert due[0].sent is True
        assert mark_due_reminders(session, now=datetime(2026, 12, 19, 9, 0, tzinfo=UTC)) == []
        rows = list(session.exec(select(Reminder).where(Reminder.user_id == 777)).all())
        assert {row.text: row.sent for row in rows} == {"到点": True, "未来": False}


def test_expiring_items_within_two_days_sorted(api) -> None:
    _, engine = api
    with Session(engine) as session:
        session.add_all(
            [
                PantryItem(user_id=888, name="过期了", expires_at=date(2026, 12, 18)),
                PantryItem(user_id=888, name="今天", expires_at=date(2026, 12, 19)),
                PantryItem(user_id=888, name="两天后", expires_at=date(2026, 12, 21)),
                PantryItem(user_id=888, name="三天后", expires_at=date(2026, 12, 22)),
                PantryItem(user_id=888, name="没日期"),
            ]
        )
        session.commit()
        items = expiring_items(session, 888, today=date(2026, 12, 19))
        assert [item["name"] for item in items] == ["过期了", "今天", "两天后"]
        assert items[0]["days_left"] == -1 and items[1]["days_left"] == 0
        assert items[2]["days_left"] == 2
