"""T-120：HttpOnly Cookie 会话 + CSRF double-submit + Cookie 路径的刷新 / 登出 / 删号。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings
from app.database import get_session
from app.main import app
from app.services.auth_cookies import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE


@pytest.fixture()
def client(monkeypatch):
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
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str = "cookie用户"):
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    return response


def _set_cookie_lines(response) -> dict[str, str]:
    lines = response.headers.get_list("set-cookie")
    return {line.split("=", 1)[0]: line for line in lines if "=" in line}


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get(CSRF_COOKIE) or ""}


def test_register_sets_httponly_cookies_and_cookie_authenticates(client) -> None:
    response = _register(client)
    lines = _set_cookie_lines(response)
    assert ACCESS_COOKIE in lines and "httponly" in lines[ACCESS_COOKIE].lower()
    assert REFRESH_COOKIE in lines and "httponly" in lines[REFRESH_COOKIE].lower()
    assert CSRF_COOKIE in lines and "httponly" not in lines[CSRF_COOKIE].lower()
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        assert "samesite=lax" in lines[name].lower()
    # 响应体仍返回 token 给脚本 / API 客户端；浏览器主要靠 Cookie。
    assert response.json()["access_token"]
    # 不带 Authorization 头，仅凭 Cookie 也能访问。
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "cookie用户"


def test_cookie_mutations_require_matching_csrf_header(client) -> None:
    body = _register(client).json()
    assert client.post("/api/pantry/items", json={"name": "鸡蛋"}).status_code == 403
    wrong = client.post(
        "/api/pantry/items", json={"name": "鸡蛋"}, headers={"X-CSRF-Token": "wrong"}
    )
    assert wrong.status_code == 403
    ok = client.post("/api/pantry/items", json={"name": "鸡蛋"}, headers=_csrf(client))
    assert ok.status_code == 201
    # GET 不需要 CSRF。
    assert client.get("/api/pantry/items").status_code == 200
    # Bearer 路径不受 CSRF 限制（API 客户端明确带 token）。
    bearer = {"Authorization": "Bearer " + body["access_token"]}
    assert client.post(
        "/api/pantry/items", headers=bearer, json={"name": "番茄"}
    ).status_code == 201


def test_cookie_refresh_rotates_cookies_without_body(client) -> None:
    _register(client)
    old_access = client.cookies.get(ACCESS_COOKIE)
    old_refresh = client.cookies.get(REFRESH_COOKIE)
    old_csrf = client.cookies.get(CSRF_COOKIE)
    response = client.post("/api/auth/refresh", headers=_csrf(client))
    assert response.status_code == 200, response.text
    assert client.cookies.get(ACCESS_COOKIE) != old_access
    assert client.cookies.get(REFRESH_COOKIE) != old_refresh
    assert client.cookies.get(CSRF_COOKIE) != old_csrf
    assert response.json()["refresh_token"]
    assert client.get("/api/auth/me").status_code == 200


def test_cookie_refresh_requires_csrf(client) -> None:
    _register(client)
    assert client.post("/api/auth/refresh").status_code == 403
    assert (
        client.post("/api/auth/refresh", headers={"X-CSRF-Token": "nope"}).status_code
        == 403
    )


def test_cookie_logout_clears_cookies_and_revokes_family(client) -> None:
    _register(client)
    old_refresh = client.cookies.get(REFRESH_COOKIE)
    old_csrf = client.cookies.get(CSRF_COOKIE)
    response = client.post("/api/auth/logout", headers=_csrf(client))
    assert response.status_code == 200
    assert client.cookies.get(ACCESS_COOKIE) is None
    assert client.cookies.get(REFRESH_COOKIE) is None
    assert client.cookies.get(CSRF_COOKIE) is None
    assert client.get("/api/auth/me").status_code == 401
    revoked = client.post(
        "/api/auth/refresh",
        headers={"X-CSRF-Token": old_csrf or ""},
        cookies={REFRESH_COOKIE: old_refresh or "", CSRF_COOKIE: old_csrf or ""},
    )
    assert revoked.status_code == 401


def test_cookie_logout_with_invalid_access_cookie_still_clears(client) -> None:
    _register(client)
    # TestClient 把单标签 testserver 归一为 testserver.local；同域覆盖成坏 access cookie。
    client.cookies.set(ACCESS_COOKIE, "not-a-valid-access-token", domain="testserver.local")
    response = client.post("/api/auth/logout", headers=_csrf(client))
    assert response.status_code == 200
    assert client.cookies.get(REFRESH_COOKIE) is None
    assert client.cookies.get(ACCESS_COOKIE) is None
    assert client.get("/api/auth/me").status_code == 401


def test_cookie_logout_requires_csrf(client) -> None:
    _register(client)
    assert client.post("/api/auth/logout").status_code == 403
    assert client.get("/api/auth/me").status_code == 200


def test_cookie_logout_all_and_delete_account_clear_cookies(client, monkeypatch) -> None:
    _register(client, "cookiedelete")
    logout_all = client.post("/api/auth/logout-all", headers=_csrf(client))
    assert logout_all.status_code == 200
    assert client.cookies.get(ACCESS_COOKIE) is None
    assert client.get("/api/auth/me").status_code == 401

    _register(client, "cookiedelete2")
    deleted = client.request(
        "DELETE", "/api/me", headers=_csrf(client), json={"password": "secret123"}
    )
    assert deleted.status_code == 204
    assert client.cookies.get(ACCESS_COOKIE) is None
    assert client.get("/api/auth/me").status_code == 401


def test_secure_flag_marks_cookies_secure(client, monkeypatch) -> None:
    monkeypatch.setattr(settings, "auth_cookie_secure", True)
    response = _register(client)
    for line in response.headers.get_list("set-cookie"):
        assert "secure" in line.lower()


def test_cookie_auth_does_not_apply_when_disabled(client, monkeypatch) -> None:
    monkeypatch.setattr(settings, "auth_cookie_enabled", False)
    response = _register(client, "nocookie")
    assert not response.headers.get_list("set-cookie")
    assert client.get("/api/auth/me").status_code == 401
