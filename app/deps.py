"""FastAPI 依赖：从 Bearer token 或 HttpOnly Cookie 取当前用户（T-09）。"""

from __future__ import annotations

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app.config import settings
from app.database import get_session
from app.models import RevokedToken, User
from app.security import decode_access_token
from app.services.auth_cookies import ACCESS_COOKIE, UNSAFE_METHODS, csrf_ok

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="未登录或 token 无效",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: Session = Depends(get_session),
) -> User:
    token: str | None = None
    from_cookie = False
    if (
        credentials is not None
        and credentials.scheme.lower() == "bearer"
        and credentials.credentials
    ):
        token = credentials.credentials
    elif settings.auth_cookie_enabled:
        candidate = request.cookies.get(ACCESS_COOKIE) or ""
        if candidate:
            token = candidate
            from_cookie = True
    if not token:
        raise _unauthorized()
    if from_cookie and request.method.upper() in UNSAFE_METHODS and not csrf_ok(request):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试。")
    try:
        payload = decode_access_token(token)
        user_id = int(payload.get("sub", ""))
        jti = str(payload.get("jti") or "")
    except (jwt.InvalidTokenError, TypeError, ValueError):
        raise _unauthorized() from None
    if not jti or session.get(RevokedToken, jti) is not None:
        raise _unauthorized()
    user = session.get(User, user_id)
    if user is None:
        raise _unauthorized()
    if int(payload.get("ver", 0) or 0) != int(user.token_version or 0):
        # 登出全部设备后 token_version 递增，旧 access token 立即失效。
        raise _unauthorized()
    # 给访问日志的 JSON 字段用（不记录用户输入内容）。
    request.state.user_id = user_id
    request.state.auth_source = "cookie" if from_cookie else "bearer"
    return user
