"""浏览器 Cookie 会话：HttpOnly access / refresh + 可读 CSRF double-submit。

- access / refresh 都是 HttpOnly，页面 JS 读不到；SameSite=Lax 挡住跨站写请求带 Cookie。
- 额外要求 Cookie 鉴权的写请求带 `X-CSRF-Token`，值等于可读的 `fridgechef_csrf` Cookie。
- `AUTH_COOKIE_SECURE=1` 时 Cookie 只在 HTTPS 下发送（生产部署必须打开）。
- Bearer 鉴权继续保留给 API 客户端 / 测试；Bearer 请求不走 CSRF 校验。
"""

from __future__ import annotations

import secrets
from typing import Literal, TypedDict

from fastapi import HTTPException, Request, Response

from app.config import settings

ACCESS_COOKIE = "fridgechef_access"
REFRESH_COOKIE = "fridgechef_refresh"
CSRF_COOKIE = "fridgechef_csrf"
CSRF_HEADER = "X-CSRF-Token"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class _CommonCookieOptions(TypedDict):
    path: str
    secure: bool
    samesite: Literal["lax"]


def _common() -> _CommonCookieOptions:
    return {
        "path": "/",
        "secure": bool(settings.auth_cookie_secure),
        "samesite": "lax",
    }


def set_auth_cookies(response: Response, *, access_token: str, refresh_token: str) -> None:
    """登录 / 注册 / 刷新后写入三枚 Cookie（access、refresh 为 HttpOnly）。"""
    common = _common()
    response.set_cookie(
        ACCESS_COOKIE,
        access_token,
        max_age=max(60, int(settings.jwt_expire_minutes) * 60),
        httponly=True,
        **common,
    )
    refresh_max_age = max(60, int(settings.refresh_token_expire_days) * 86_400)
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        max_age=refresh_max_age,
        httponly=True,
        **common,
    )
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=refresh_max_age,
        httponly=False,
        **common,
    )


def clear_auth_cookies(response: Response) -> None:
    common = _common()
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, httponly=name != CSRF_COOKIE, **common)


def csrf_ok(request: Request) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE) or ""
    header = request.headers.get(CSRF_HEADER) or ""
    return bool(cookie) and secrets.compare_digest(cookie, header)


def require_csrf(request: Request) -> None:
    if not csrf_ok(request):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试。")
