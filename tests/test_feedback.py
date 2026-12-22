"""T-158 回答反馈：点赞/点踩 → AuditEvent 持久计数 + 进程内指标；校验消息归属。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import ChatMessage
from app.services.metrics import metrics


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


def _register(client: TestClient, username: str) -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def test_feedback_summary_audit_and_metrics(api) -> None:
    client, engine = api
    headers, user_id = _register(client, "反馈用户")
    with Session(engine) as session:
        message = ChatMessage(user_id=user_id, role="assistant", content="番茄炒蛋做法")
        session.add(message)
        session.commit()
        session.refresh(message)
        message_id = message.id
    before = dict(metrics.snapshot().get("feedback", {}))

    first = client.post("/api/feedback", headers=headers, json={"helpful": True})
    assert first.status_code == 201 and first.json()["ok"] is True
    second = client.post(
        "/api/feedback",
        headers=headers,
        json={"helpful": False, "message_id": message_id, "reason": "事实不准"},
    )
    assert second.status_code == 201
    assert second.json()["message_id"] == message_id

    summary = client.get("/api/feedback/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json() == {"helpful": 1, "unhelpful": 1, "total": 2}

    after = metrics.snapshot()["feedback"]
    assert after["helpful"] - before.get("helpful", 0) == 1
    assert after["unhelpful"] - before.get("unhelpful", 0) == 1

    audit = client.get("/api/me/audit-log", headers=headers).json()["events"]
    actions = {event["action"] for event in audit}
    assert {"feedback.helpful", "feedback.unhelpful"} <= actions
    unhelpful = next(event for event in audit if event["action"] == "feedback.unhelpful")
    assert "事实不准" in (unhelpful.get("detail") or "")


def test_feedback_requires_auth_and_own_message(api) -> None:
    client, engine = api
    headers_a, _ = _register(client, "反馈甲")
    headers_b, user_b = _register(client, "反馈乙")
    with Session(engine) as session:
        message = ChatMessage(user_id=user_b, role="assistant", content="别人的回答")
        session.add(message)
        session.commit()
        session.refresh(message)
        message_id = message.id

    assert client.post("/api/feedback", json={"helpful": True}).status_code == 401
    assert client.get("/api/feedback/summary").status_code == 401
    assert (
        client.post(
            "/api/feedback", headers=headers_a, json={"helpful": True, "message_id": message_id}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/feedback", headers=headers_a, json={"helpful": True, "message_id": 999999}
        ).status_code
        == 404
    )
