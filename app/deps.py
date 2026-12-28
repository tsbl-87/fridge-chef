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
from app.services.fitness import profile_direction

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
    # 云沙箱会注入它自己的 Authorization 头；显式 Bearer 也可能只是无效平台头。
    # 逐个尝试显式自定义头、Bearer、Cookie，只采用第一个能通过验签/吊销/版本的。
    # 有效的显式 Bearer 走 API 路径，不受 CSRF 限制；只有最终采用 Cookie 时才查 CSRF。
    candidates: list[tuple[str, str]] = []
    header_token = (request.headers.get("x-access-token") or "").strip()
    if header_token:
        candidates.append((header_token, "header"))
    if (
        credentials is not None
        and credentials.scheme.lower() == "bearer"
        and credentials.credentials
    ):
        candidates.append((credentials.credentials, "bearer"))
    if settings.auth_cookie_enabled:
        cookie_token = request.cookies.get(ACCESS_COOKIE) or ""
        if cookie_token:
            candidates.append((cookie_token, "cookie"))
    if not candidates:
        raise _unauthorized()

    user: User | None = None
    user_id = 0
    auth_source = ""
    for token, source in candidates:
        try:
            payload = decode_access_token(token)
            candidate_user_id = int(payload.get("sub", ""))
            jti = str(payload.get("jti") or "")
        except (jwt.InvalidTokenError, TypeError, ValueError):
            continue
        if not jti or session.get(RevokedToken, jti) is not None:
            continue
        candidate_user = session.get(User, candidate_user_id)
        if candidate_user is None:
            continue
        if int(payload.get("ver", 0) or 0) != int(candidate_user.token_version or 0):
            continue
        user = candidate_user
        user_id = candidate_user_id
        auth_source = "cookie" if source == "cookie" else "bearer"
        break
    if user is None:
        raise _unauthorized()
    if auth_source == "cookie" and request.method.upper() in UNSAFE_METHODS and not csrf_ok(request):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试。")
    # 给访问日志的 JSON 字段用（不记录用户输入内容）。
    request.state.user_id = user_id
    request.state.auth_source = auth_source
    return user


def get_profile_ready_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """历史兼容依赖：不再补建默认档案，缺项时由调用方返回明确提示。"""
    return current_user


def _require_direction(current_user: User, expected: str, label: str) -> User:
    if profile_direction(current_user) != expected:
        raise HTTPException(
            status_code=403,
            detail=f"只有{label}对话中才能查看，请先切换到「{label}」模式。",
        )
    return current_user


def get_fitness_mode_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """健身档案只允许在健身模式对话中查看/保存。"""
    return _require_direction(current_user, "fitness", "健身")


def get_medical_mode_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """医疗病例只允许在医疗健康模式对话中查看/更新。"""
    return _require_direction(current_user, "medical", "医疗健康")


def get_page_user(
    request: Request,
    session: Session = Depends(get_session),
) -> User | None:
    """读取当前浏览器 Cookie 会话，供 HTML 页面按对话模式限制访问。"""
    if not settings.auth_cookie_enabled:
        return None
    token = (request.cookies.get(ACCESS_COOKIE) or "").strip()
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        user_id = int(payload.get("sub", ""))
        jti = str(payload.get("jti") or "")
    except (jwt.InvalidTokenError, TypeError, ValueError):
        return None
    if not jti or session.get(RevokedToken, jti) is not None:
        return None
    user = session.get(User, user_id)
    if user is None or int(payload.get("ver", 0) or 0) != int(user.token_version or 0):
        return None
    return user
