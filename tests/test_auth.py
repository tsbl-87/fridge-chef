"""T-09 验收：注册 / 登录 / me / JWT / 用户名唯一 / 密码哈希。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import User
from app.security import create_access_token
from app.services.rate_limit import configure_rate_limit_engine, limiter


@pytest.fixture()
def client():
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
    configure_rate_limit_engine(engine)
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        try:
            limiter.reset()
        finally:
            configure_rate_limit_engine(None)
            app.dependency_overrides.clear()


def _register(client: TestClient, username: str = "龙", password: str = "secret123"):
    return client.post("/api/auth/register", json={"username": username, "password": password})


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_login_me(client: TestClient) -> None:
    response = _register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["username"] == "龙"

    token = body["access_token"]
    me = client.get("/api/auth/me", headers=_auth(token))
    assert me.status_code == 200
    assert me.json()["username"] == "龙"

    login = client.post("/api/auth/login", json={"username": "龙", "password": "secret123"})
    assert login.status_code == 200
    assert login.json()["token_type"] == "bearer"


def test_duplicate_username_409(client: TestClient) -> None:
    assert _register(client).status_code == 201
    response = _register(client)
    assert response.status_code == 409
    assert response.json()["detail"] == "用户名已被使用"


def test_username_allows_single_char_and_trims(client: TestClient) -> None:
    response = _register(client, username=" 龙 ")
    assert response.status_code == 201
    assert response.json()["user"]["username"] == "龙"


@pytest.mark.parametrize("username", ["", "   ", "a" * 21])
def test_invalid_username_422(client: TestClient, username: str) -> None:
    assert _register(client, username=username).status_code == 422


def test_short_password_422(client: TestClient) -> None:
    assert _register(client, password="1234567").status_code == 422


def test_login_wrong_password_or_unknown_user_401(client: TestClient) -> None:
    assert _register(client).status_code == 201
    assert client.post("/api/auth/login", json={"username": "龙", "password": "wrongpass"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "无此人", "password": "secret123"}).status_code == 401


def test_me_requires_token(client: TestClient) -> None:
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert client.get("/api/auth/me", headers=_auth("not.a.jwt")).status_code == 401


def test_expired_token_401(client: TestClient) -> None:
    assert _register(client).status_code == 201
    token = create_access_token(user_id=1, expires_minutes=-1)
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_logout_revokes_access_token(client: TestClient) -> None:
    response = _register(client, username="登出用户")
    token = response.json()["access_token"]
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 200
    logout = client.post("/api/auth/logout", headers=_auth(token))
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_login_rate_limit_returns_429_and_retry_after(client: TestClient, monkeypatch) -> None:
    from app.config import settings

    limiter.reset()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 2)
    try:
        _register(client, username="限流用户")
        for _ in range(2):
            assert client.post(
                "/api/auth/login",
                json={"username": "限流用户", "password": "wrong-pass"},
            ).status_code == 401
        blocked = client.post(
            "/api/auth/login",
            json={"username": "限流用户", "password": "wrong-pass"},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1
    finally:
        limiter.reset()


def test_password_is_bcrypt_hashed(client: TestClient) -> None:
    assert _register(client).status_code == 201
    session = next(app.dependency_overrides[get_session]())
    user = session.exec(select(User)).one()
    assert user.password_hash != "secret123"
    assert user.password_hash.startswith("$2b$")
    session.close()


def test_patch_username(client: TestClient) -> None:
    response = _register(client)
    token = response.json()["access_token"]
    assert _register(client, username="小陈爱做饭").status_code == 201

    updated = client.patch("/api/auth/me", headers=_auth(token), json={"username": "龙哥"})
    assert updated.status_code == 200
    assert updated.json()["username"] == "龙哥"
    assert client.get("/api/auth/me", headers=_auth(token)).json()["username"] == "龙哥"

    conflict = client.patch("/api/auth/me", headers=_auth(token), json={"username": "小陈爱做饭"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == "用户名已被使用"
