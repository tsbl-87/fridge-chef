"""安全加固与隐私接口的回归：安全头、限流、数据导出、删号。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import Settings, settings
from app.database import get_session
from app.main import app
from app.models import PantryItem, User
from app.services.rate_limit import configure_rate_limit_engine, limiter
from data.seed import seed_recipes


@pytest.fixture()
def api():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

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


def _register(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/auth/register",
        json={"username": "隐私测试用户", "password": "secret123"},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_security_headers_and_request_id() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health", headers={"X-Request-ID": "trace-123"})
        docs = client.get("/docs")
    assert response.headers["X-Request-ID"] == "trace-123"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert "script-src 'self'" in response.headers["Content-Security-Policy"]
    assert "unsafe-inline" in docs.headers["Content-Security-Policy"]


def test_ui_and_static_assets_revalidate_cache() -> None:
    with TestClient(app) as client:
        for path in ("/ui", "/ui/settings", "/static/chat.css", "/static/chat.html"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert response.headers.get("cache-control") == "no-cache", path
        api = client.get("/api/health")
        assert api.status_code == 200
        assert "cache-control" not in api.headers


def test_jwt_secret_missing_or_placeholder_rejected(monkeypatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    monkeypatch.setenv("JWT_SECRET", "dev-only-change-me-please-use-a-32-byte-secret")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    monkeypatch.setenv("JWT_SECRET", "x" * 31)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_ai_endpoint_rate_limit(api, monkeypatch) -> None:
    client, _ = api
    headers = _register(client)
    limiter.reset()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "ai_rate_limit_per_minute", 1)
    try:
        first = client.post(
            "/api/recipes/generate",
            headers=headers,
            json={"ingredients": ["盐"], "extra_ingredients": ["水"]},
        )
        assert first.status_code == 400  # 有效进入服务层但没有调用模型
        second = client.post(
            "/api/recipes/generate",
            headers=headers,
            json={"ingredients": ["盐"], "extra_ingredients": ["水"]},
        )
        assert second.status_code == 429
        assert int(second.headers["Retry-After"]) >= 1
    finally:
        limiter.reset()


def test_export_and_delete_account(api) -> None:
    client, engine = api
    headers = _register(client)
    assert client.post(
        "/api/pantry/items", headers=headers, json={"name": "鸡蛋", "unit": "个"}
    ).status_code == 201

    exported = client.get("/api/me/export", headers=headers)
    assert exported.status_code == 200
    body = exported.json()
    assert body["account"]["username"] == "隐私测试用户"
    assert body["pantry_items"][0]["name"] == "鸡蛋"
    assert "password_hash" not in exported.text

    assert client.request(
        "DELETE", "/api/me", headers=headers, json={"password": "wrong-password"}
    ).status_code == 401
    deleted = client.request(
        "DELETE", "/api/me", headers=headers, json={"password": "secret123"}
    )
    assert deleted.status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    with Session(engine) as session:
        assert session.exec(select(User)).all() == []
        assert session.exec(select(PantryItem)).all() == []
