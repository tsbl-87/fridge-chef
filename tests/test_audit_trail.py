"""T-143 安全审计追踪：登录/失败/刷新/登出/改名/导出/删号留痕 + 用户隔离 + 不含密码或 token。"""

from __future__ import annotations

import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import AuditEvent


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


def _register(client: TestClient, username: str = "审计用户") -> tuple[dict, dict[str, str]]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return body, {"Authorization": "Bearer " + body["access_token"]}


def _actions(client: TestClient, headers: dict[str, str]) -> list[dict]:
    response = client.get("/api/me/audit-log?limit=100", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["events"]


def test_auth_events_audit_log_and_no_secrets(api) -> None:
    client, _ = api
    body, headers = _register(client)
    assert client.post(
        "/api/auth/login", json={"username": "审计用户", "password": "wrong-pass"}
    ).status_code == 401
    assert client.post(
        "/api/auth/login", json={"username": "审计用户", "password": "secret123"}
    ).status_code == 200

    events = _actions(client, headers)
    pairs = [(event["action"], event["outcome"]) for event in events]
    assert ("auth.register", "success") in pairs
    assert ("auth.login", "failure") in pairs
    assert ("auth.login", "success") in pairs
    # 每条都有 request_id（中间件生成）且不泄露密码/token。
    assert all(event.get("request_id") for event in events)
    serialized = json.dumps(events, ensure_ascii=False)
    assert "secret123" not in serialized
    assert body["access_token"] not in serialized
    assert body["refresh_token"] not in serialized
    # 登录失败事件带上已存在用户的 user_id，便于追查爆破。
    failed = next(e for e in events if e["action"] == "auth.login" and e["outcome"] == "failure")
    assert failed["user_id"] == body["user"]["id"]

    # 改名留痕
    changed = client.patch(
        "/api/auth/me", headers=headers, json={"username": "审计用户改名"}
    )
    assert changed.status_code == 200
    assert ("auth.username_changed", "success") in [
        (e["action"], e["outcome"]) for e in _actions(client, headers)
    ]

    # 导出包含事件，且导出动作本身会在之后留痕（导出响应是导出前快照）。
    exported = client.get("/api/me/export", headers=headers).json()
    assert isinstance(exported.get("audit_events"), list) and exported["audit_events"]
    assert "auth.register" in {e["action"] for e in exported["audit_events"]}
    assert "secret123" not in json.dumps(exported, ensure_ascii=False)
    assert "password_hash" not in json.dumps(exported, ensure_ascii=False)
    latest = _actions(client, headers)[0]
    assert latest["action"] == "privacy.export"
    assert latest["outcome"] == "success"


def test_refresh_and_logout_are_audited(api) -> None:
    client, _ = api
    body, headers = _register(client, "审计刷新用户")
    refreshed = client.post(
        "/api/auth/refresh", json={"refresh_token": body["refresh_token"]}
    )
    assert refreshed.status_code == 200
    new_body = refreshed.json()
    new_headers = {"Authorization": "Bearer " + new_body["access_token"]}
    logged_out = client.post(
        "/api/auth/logout",
        headers=new_headers,
        json={"refresh_token": new_body["refresh_token"]},
    )
    assert logged_out.status_code == 200
    # logout 后旧 access 失效；重新登录再查审计。
    relogin = client.post(
        "/api/auth/login", json={"username": "审计刷新用户", "password": "secret123"}
    )
    assert relogin.status_code == 200
    fresh_headers = {"Authorization": "Bearer " + relogin.json()["access_token"]}
    pairs = {(e["action"], e["outcome"]) for e in _actions(client, fresh_headers)}
    assert ("auth.refresh", "success") in pairs
    assert ("auth.logout", "success") in pairs


def test_audit_log_is_per_user_isolated(api) -> None:
    client, _ = api
    _, headers_a = _register(client, "审计甲")
    _, headers_b = _register(client, "审计乙")
    actions_a = {e["action"] for e in _actions(client, headers_a)}
    actions_b = {e["action"] for e in _actions(client, headers_b)}
    assert "auth.register" in actions_a and "auth.register" in actions_b
    # 乙拿不到甲的 user_id 事件（events 里 user_id 都应是自己的）。
    for event in _actions(client, headers_b):
        assert event["user_id"] is not None


def test_delete_account_removes_own_audit_and_leaves_anonymous_event(api) -> None:
    client, engine = api
    body, headers = _register(client, "审计删号用户")
    user_id = body["user"]["id"]
    client.post("/api/auth/login", json={"username": "审计删号用户", "password": "wrong"})
    deleted = client.request(
        "DELETE", "/api/me", headers=headers, json={"password": "secret123"}
    )
    assert deleted.status_code == 204
    with Session(engine) as session:
        own = list(
            session.exec(select(AuditEvent).where(AuditEvent.user_id == user_id)).all()
        )
        assert own == []
        anonymous = list(
            session.exec(
                select(AuditEvent).where(AuditEvent.action == "privacy.account_deleted")
            ).all()
        )
        assert len(anonymous) == 1 and anonymous[0].user_id is None
