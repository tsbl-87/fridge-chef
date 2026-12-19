"""密码哈希与 JWT（T-09）；刷新令牌只存哈希。"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import bcrypt
import jwt

from app.config import settings


def hash_password(password: str) -> str:
    """bcrypt 加盐哈希；数据库只存哈希。"""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(
    user_id: int,
    expires_minutes: int | None = None,
    token_version: int = 0,
    family_id: str | None = None,
) -> str:
    """JWT：sub=user.id，默认 24 小时过期；ver 对应 User.token_version。

    fam 是刷新令牌轮换链的 family_id：登出时即使客户端没带 refresh_token，
    服务端也能凭它撤销整条会话链。
    """
    now = datetime.now(timezone.utc)
    ttl = settings.jwt_expire_minutes if expires_minutes is None else expires_minutes
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=ttl),
        "jti": uuid4().hex,
        "ver": int(token_version or 0),
    }
    if family_id:
        payload["fam"] = family_id
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


def new_refresh_token() -> str:
    """不透明刷新令牌（256 位随机）；客户端只保存这一串。"""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """数据库只存 SHA-256，泄漏库也无法直接拿刷新令牌。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
