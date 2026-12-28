"""敏感个人信息单独同意（PIPL §29/§30）：授予/撤回/审计/导出/生产闸门。"""

from __future__ import annotations

from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.routers import profile as profile_router
from app.routers.consent import SENSITIVE_CONSENT_VERSION


def _engine():
    return create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )


def _client(engine) -> TestClient:
    def override() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override
    return TestClient(app)


def _register(client: TestClient, username: str = "同意用户") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _profile_payload() -> dict[str, object]:
    return {
        "sex": "male",
        "age": 30,
        "height_cm": 175,
        "weight_kg": 70,
        "activity_level": "moderate",
        "goal": "maintain",
        "fitness_goals": [],
    }


def test_sensitive_consent_grant_revoke_audit_and_export() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with _client(engine) as client:
        headers = _register(client)
        assert client.get("/api/consent/sensitive").status_code == 401

        before = client.get("/api/consent/sensitive", headers=headers).json()
        assert before["granted"] is False
        assert before["type"] == "sensitive_personal_information"
        assert "敏感个人信息" in before["consent_text"]

        granted = client.post("/api/consent/sensitive", headers=headers, json={"granted": True})
        assert granted.status_code == 200
        body = granted.json()
        assert body["granted"] is True
        assert body["policy_version"] == SENSITIVE_CONSENT_VERSION
        assert body["granted_at"]

        exported = client.get("/api/me/export", headers=headers).json()
        assert exported["profile"]["sensitive_consent_version"] == SENSITIVE_CONSENT_VERSION
        assert exported["profile"]["sensitive_consent_at"]

        audit = client.get("/api/me/audit-log", headers=headers).json()["events"]
        assert any(e["action"] == "privacy.sensitive_consent_granted" for e in audit)

        revoked = client.post(
            "/api/consent/sensitive", headers=headers, json={"granted": False}
        )
        assert revoked.status_code == 200
        assert revoked.json()["granted"] is False
        assert revoked.json()["granted_at"] is None
        audit = client.get("/api/me/audit-log", headers=headers).json()["events"]
        assert any(e["action"] == "privacy.sensitive_consent_revoked" for e in audit)
    app.dependency_overrides.clear()


def test_production_profile_gate_requires_sensitive_consent(monkeypatch) -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with _client(engine) as client:
        headers = _register(client, "生产闸门用户")
        monkeypatch.setattr(profile_router.settings, "app_env", "production")
        assert client.post(
            "/api/profile/direction", headers=headers, json={"direction": "fitness"}
        ).status_code == 200
        blocked = client.put("/api/profile", headers=headers, json=_profile_payload())
        assert blocked.status_code == 403
        assert "单独同意" in blocked.text

        granted = client.post("/api/consent/sensitive", headers=headers, json={"granted": True})
        assert granted.json()["granted"] is True
        allowed = client.put("/api/profile", headers=headers, json=_profile_payload())
        assert allowed.status_code == 200
    app.dependency_overrides.clear()
