"""模式访问规则：普通不能看健身档案/医疗病例，对应对话内才可查看。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import User
from app.services.auth_cookies import CSRF_COOKIE
from app.services.tools import execute_tool

PROFILE = {
    "sex": "male",
    "age": 25,
    "height_cm": 175,
    "weight_kg": 70,
    "activity_level": "moderate",
    "goal": "gain_muscle",
    "fitness_goals": ["gain_muscle"],
}


@pytest.fixture()
def ctx(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    monkeypatch.setattr(settings, "auth_cookie_enabled", True)
    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get(CSRF_COOKIE) or ""}


def _register(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register", json={"username": "模式访问用户", "password": "secret123"}
    )
    assert response.status_code == 201, response.text


def _switch(client: TestClient, direction: str) -> None:
    response = client.post(
        "/api/profile/direction",
        headers=_csrf(client),
        json={"direction": direction},
    )
    assert response.status_code == 200, response.text


def test_normal_denies_profile_and_medical_case_pages_and_apis(ctx) -> None:
    client, _engine = ctx
    _register(client)
    assert client.get("/ui/fitness?tab=profile", follow_redirects=False).status_code == 307
    blocked = client.get("/ui/health-rules")
    assert blocked.status_code == 403
    assert "医疗健康" in blocked.text and "当前对话不能查看医疗病例" in blocked.text
    assert client.get("/api/profile").status_code == 403
    assert client.put("/api/profile", headers=_csrf(client), json=PROFILE).status_code == 403
    assert client.get("/api/profile/targets").status_code == 403
    assert client.get("/api/medical/rules").status_code == 403
    assert client.get("/api/medical/today").status_code == 403
    assert client.get("/api/medical/reminder").status_code == 403
    # 今日训练仍是一般健康功能，不属于健身档案。
    assert client.get("/ui/fitness?tab=today").status_code == 200


def test_each_direction_only_opens_its_own_record(ctx) -> None:
    client, engine = ctx
    _register(client)
    _switch(client, "fitness")
    page = client.get("/ui/fitness?tab=profile")
    assert page.status_code == 200
    assert 'id="panel-profile"' in page.text
    assert client.get("/api/profile").status_code == 200
    assert client.put("/api/profile", headers=_csrf(client), json=PROFILE).status_code == 200
    assert client.get("/api/medical/rules").status_code == 403

    _switch(client, "medical")
    assert client.get("/ui/fitness?tab=profile", follow_redirects=False).status_code == 307
    rules = client.get("/ui/health-rules")
    assert rules.status_code == 200
    assert client.get("/api/medical/rules").status_code == 200
    assert client.get("/api/profile").status_code == 403

    _switch(client, "healthy")
    assert client.get("/api/profile").status_code == 403
    assert client.get("/api/medical/rules").status_code == 403

    with Session(engine) as session:
        user = session.exec(select(User)).one()
        profile_tool = execute_tool(
            "get_fitness_profile", {}, current_user=user, session=session
        )
        assert profile_tool["profile"] is None
        assert "只有健身对话" in profile_tool["message"]
        case_tool = execute_tool(
            "health_rules", {"action": "rules"}, current_user=user, session=session
        )
        assert "只有医疗健康对话" in case_tool["error"]


def test_normal_pages_do_not_prefetch_or_fetch_medical_case_data() -> None:
    client = TestClient(app)
    auth_boot = client.get("/static/auth-boot.js").text
    assert '"/ui/health-rules"' not in auth_boot
    assert '["/ui/health", "/ui/fitness", "/ui/recipes", "/ui/settings"]' in auth_boot
    assert '"/ui/tools"' not in auth_boot
    report_plus = client.get("/static/report-plus.js").text
    assert 'api("/api/profile/direction")' in report_plus
    direction_at = report_plus.index('api("/api/profile/direction")')
    reminder_at = report_plus.index('api("/api/medical/reminder")')
    assert direction_at < reminder_at
    assert 'direction.direction !== "medical"' in report_plus
