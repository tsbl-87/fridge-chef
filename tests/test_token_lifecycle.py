"""P1-2：刷新令牌轮换、复用检测、登出全部设备与过期清理回归。"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import RefreshToken, RevokedToken, User
from app.security import create_access_token, hash_refresh_token
from app.services.tokens import cleanup_expired_tokens


@pytest.fixture()
def ctx():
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


def _register(
    client: TestClient, username: str = "刷新测试"
) -> tuple[dict[str, str], dict]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, body


def _refresh(client: TestClient, raw_refresh: str):
    return client.post("/api/auth/refresh", json={"refresh_token": raw_refresh})


def test_register_login_issue_refresh_token_and_store_only_hash(ctx) -> None:
    client, engine = ctx
    headers, body = _register(client)
    access = body["access_token"]
    refresh = body["refresh_token"]
    assert refresh and refresh != access
    assert len(refresh) >= 40
    with Session(engine) as session:
        rows = session.exec(select(RefreshToken)).all()
        assert len(rows) == 1
        row = rows[0]
        assert row.token_hash == hash_refresh_token(refresh)
        assert row.token_hash != refresh
        assert row.used_at is None and row.revoked_at is None
        assert row.family_id

    login = client.post(
        "/api/auth/login", json={"username": "刷新测试", "password": "secret123"}
    )
    assert login.status_code == 200
    second = login.json()
    assert second["refresh_token"] and second["refresh_token"] != refresh
    with Session(engine) as session:
        rows = session.exec(select(RefreshToken)).all()
        assert len(rows) == 2
        assert len({row.family_id for row in rows}) == 2

    refreshed = _refresh(client, refresh)
    assert refreshed.status_code == 200
    new_body = refreshed.json()
    assert new_body["refresh_token"] != refresh
    assert new_body["access_token"] != access
    me = client.get("/api/auth/me", headers={"Authorization": "Bearer " + new_body["access_token"]})
    assert me.status_code == 200


def test_refresh_rotation_links_family_and_reuse_revokes_family(ctx) -> None:
    client, engine = ctx
    original_headers, body = _register(client)
    first = body["refresh_token"]

    rotated = _refresh(client, first)
    assert rotated.status_code == 200
    second = rotated.json()["refresh_token"]
    with Session(engine) as session:
        rows = session.exec(select(RefreshToken).order_by(RefreshToken.id)).all()
        assert len(rows) == 2
        assert rows[0].family_id == rows[1].family_id
        assert rows[0].used_at is not None
        assert rows[0].replaced_by_hash == rows[1].token_hash

    # 已轮换的旧令牌再次使用 → 复用检测：401 且整个 family 被撤销。
    reused = _refresh(client, first)
    assert reused.status_code == 401
    assert "已被使用" in reused.json()["detail"]
    blocked = _refresh(client, second)
    assert blocked.status_code == 401
    # 复用判定为可能泄露：已有 access token 也立即失效（token_version 递增）。
    assert client.get("/api/auth/me", headers=original_headers).status_code == 401
    with Session(engine) as session:
        rows = session.exec(select(RefreshToken)).all()
        assert all(row.revoked_at is not None for row in rows)
        assert session.exec(select(User)).one().token_version == 1

    # 重新登录获得全新的 family 后恢复可用。
    login = client.post(
        "/api/auth/login", json={"username": "刷新测试", "password": "secret123"}
    )
    assert login.status_code == 200
    fresh = login.json()["refresh_token"]
    assert _refresh(client, fresh).status_code == 200


def test_refresh_rejects_unknown_expired_and_revoked_tokens(ctx) -> None:
    client, engine = ctx
    headers, body = _register(client)
    assert _refresh(client, "x" * 60).status_code == 401

    expires_past = datetime.now(timezone.utc) - timedelta(minutes=1)
    with Session(engine) as session:
        rows = session.exec(select(RefreshToken)).all()
        session.get(RefreshToken, rows[0].id).expires_at = expires_past
        session.add(session.get(RefreshToken, rows[0].id))
        session.commit()
    expired = _refresh(client, body["refresh_token"])
    assert expired.status_code == 401
    assert "失效" in expired.json()["detail"]

    fresh = client.post(
        "/api/auth/login", json={"username": "刷新测试", "password": "secret123"}
    ).json()["refresh_token"]
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    # 没有带 refresh_token 的旧式登出照样吊销 access；refresh 仍可用于新会话。
    # 这里只验证 logout 后再刷新仍能拿到健康的新 token（登出 access 不影响 refresh）。
    assert _refresh(client, fresh).status_code == 200


def test_logout_with_refresh_token_revokes_its_family(ctx) -> None:
    client, engine = ctx
    headers, body = _register(client)
    rotated = _refresh(client, body["refresh_token"])
    newer = rotated.json()["refresh_token"]

    logged_out = client.post(
        "/api/auth/logout",
        headers=headers,
        json={"refresh_token": newer},
    )
    assert logged_out.status_code == 200
    assert logged_out.json() == {"ok": True}
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert _refresh(client, newer).status_code == 401
    assert _refresh(client, body["refresh_token"]).status_code == 401

    # 别人的刷新令牌不能被拿来撤销对方的会话。
    _, other_body = _register(client, "另一个用户")
    _, victim_body = _register(client, "受害者用户")
    attacker = {"Authorization": "Bearer " + other_body["access_token"]}
    response = client.post(
        "/api/auth/logout",
        headers=attacker,
        json={"refresh_token": victim_body["refresh_token"]},
    )
    assert response.status_code == 200
    assert _refresh(client, victim_body["refresh_token"]).status_code == 200


def test_logout_without_body_still_revokes_access_token_family(ctx) -> None:
    client, _ = ctx
    headers, body = _register(client)
    rotated = _refresh(client, body["refresh_token"])
    newer = rotated.json()["refresh_token"]
    # 旧客户端只带 Authorization 不带 body：access 里的 fam 仍能定位并撤销刷新链。
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert _refresh(client, newer).status_code == 401


def test_logout_all_invalidates_all_access_and_refresh_tokens(ctx) -> None:
    client, engine = ctx
    headers_a, body_a = _register(client)
    login = client.post(
        "/api/auth/login", json={"username": "刷新测试", "password": "secret123"}
    )
    body_b = login.json()
    assert client.get(
        "/api/auth/me", headers={"Authorization": "Bearer " + body_b["access_token"]}
    ).status_code == 200

    result = client.post("/api/auth/logout-all", headers=headers_a)
    assert result.status_code == 200
    payload = result.json()
    assert payload["ok"] is True
    assert payload["revoked_refresh_tokens"] >= 2
    assert payload["token_version"] == 1

    for access in (body_a["access_token"], body_b["access_token"]):
        assert client.get(
            "/api/auth/me", headers={"Authorization": "Bearer " + access}
        ).status_code == 401
    assert _refresh(client, body_a["refresh_token"]).status_code == 401
    assert _refresh(client, body_b["refresh_token"]).status_code == 401
    with Session(engine) as session:
        user = session.exec(select(User).where(User.username == "刷新测试")).one()
        assert user.token_version == 1

    # 版本递增后重新登录拿到的新 access token 正常可用。
    again = client.post(
        "/api/auth/login", json={"username": "刷新测试", "password": "secret123"}
    ).json()
    assert client.get(
        "/api/auth/me", headers={"Authorization": "Bearer " + again["access_token"]}
    ).status_code == 200
    assert _refresh(client, again["refresh_token"]).status_code == 200


def test_access_token_with_wrong_version_is_rejected(ctx) -> None:
    client, engine = ctx
    _, body = _register(client)
    user_id = body["user"]["id"]
    stale = create_access_token(user_id, token_version=99)
    assert client.get(
        "/api/auth/me", headers={"Authorization": "Bearer " + stale}
    ).status_code == 401
    legacy = create_access_token(user_id)  # 默认 ver=0，与当前用户一致
    assert client.get(
        "/api/auth/me", headers={"Authorization": "Bearer " + legacy}
    ).status_code == 200


def test_cleanup_expired_tokens(ctx) -> None:
    _, engine = ctx
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add_all([
            RevokedToken(jti="expired-1", expires_at=now - timedelta(hours=1)),
            RevokedToken(jti="valid-1", expires_at=now + timedelta(hours=1)),
            RefreshToken(
                user_id=1,
                family_id="f1",
                token_hash="h-expired",
                expires_at=now - timedelta(days=1),
            ),
            RefreshToken(
                user_id=1,
                family_id="f2",
                token_hash="h-valid",
                expires_at=now + timedelta(days=1),
            ),
        ])
        session.commit()
        removed = cleanup_expired_tokens(session, now=now)
        assert removed == {"revoked_access_tokens": 1, "refresh_tokens": 1}
        jtis = {row.jti for row in session.exec(select(RevokedToken)).all()}
        hashes = {row.token_hash for row in session.exec(select(RefreshToken)).all()}
    assert jtis == {"valid-1"}
    assert hashes == {"h-valid"}


def test_delete_account_removes_refresh_tokens(ctx) -> None:
    client, engine = ctx
    headers, body = _register(client)
    assert client.request(
        "DELETE", "/api/me", headers=headers, json={"password": "secret123"}
    ).status_code == 204
    with Session(engine) as session:
        assert session.exec(select(RefreshToken)).all() == []
    assert _refresh(client, body["refresh_token"]).status_code == 401
