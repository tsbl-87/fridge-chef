"""账号：注册 / 登录 / 我（T-09，FR-01）。"""

from datetime import UTC, datetime

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.config import settings
from app.database import get_session
from app.deps import bearer_scheme, get_current_user
from app.models import RevokedToken, User
from app.schemas import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UsernameUpdate,
    UserPublic,
)
from app.security import create_access_token, decode_access_token, hash_password, verify_password
from app.services.audit import record_audit
from app.services.auth_cookies import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    clear_auth_cookies,
    csrf_ok,
    set_auth_cookies,
)
from app.services.rate_limit import client_identity, enforce_rate_limit
from app.services.tokens import (
    issue_refresh_token,
    logout_all_devices,
    revoke_by_raw_token,
    revoke_refresh_family,
    rotate_refresh_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

DUPLICATE_USERNAME = "用户名已被使用"


def _token_response(
    user: User,
    session: Session,
    response: Response,
    refresh_token: str | None = None,
    family_id: str | None = None,
) -> TokenResponse:
    if refresh_token is None:
        refresh_token, family_id = issue_refresh_token(session, user.id or 0)
    access_token = create_access_token(
        user.id or 0,
        token_version=int(user.token_version or 0),
        family_id=family_id,
    )
    if settings.auth_cookie_enabled:
        # 浏览器会话：HttpOnly Cookie；响应体仍返回 token 供脚本 / API 客户端使用。
        set_auth_cookies(response, access_token=access_token, refresh_token=refresh_token)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=UserPublic.model_validate(user),
    )


def _read_token_payload(token: str) -> dict:
    """登出时可容忍过期 access（Cookie 可能已过期），解不开就返回空。"""
    if not token:
        return {}
    try:
        return decode_access_token(token)
    except jwt.InvalidTokenError:
        return {}


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="注册（用户名自己填，1–20 字，允许单字）",
)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> TokenResponse:
    enforce_rate_limit(
        "auth-register",
        client_identity(request),
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    existing = session.exec(select(User).where(User.username == payload.username)).first()
    if existing:
        raise HTTPException(status_code=409, detail=DUPLICATE_USERNAME)

    user = User(username=payload.username, password_hash=hash_password(payload.password))
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail=DUPLICATE_USERNAME) from None
    session.refresh(user)
    result = _token_response(user, session, response)
    record_audit(session, action="auth.register", user_id=user.id, request=request)
    return result


@router.post("/login", response_model=TokenResponse, summary="登录")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> TokenResponse:
    enforce_rate_limit(
        "auth-login",
        f"{client_identity(request)}:{payload.username.lower()}",
        limit=settings.login_rate_limit_per_minute,
        window_seconds=60,
    )
    user = session.exec(select(User).where(User.username == payload.username)).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        record_audit(
            session,
            action="auth.login",
            outcome="failure",
            user_id=user.id if user is not None else None,
            request=request,
        )
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    result = _token_response(user, session, response)
    record_audit(session, action="auth.login", user_id=user.id, request=request)
    return result


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="用刷新令牌换新 access + 新 refresh（轮换；旧令牌复用会撤销整条会话链）",
)
def refresh_tokens(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = None,
    session: Session = Depends(get_session),
) -> TokenResponse:
    enforce_rate_limit(
        "auth-refresh",
        client_identity(request),
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    raw_token = payload.refresh_token if payload is not None else ""
    if not raw_token:
        # Cookie 会话：refresh 是 HttpOnly，浏览器 JS 读不到，直接读 Cookie。
        raw_token = request.cookies.get(REFRESH_COOKIE) or ""
        if raw_token and not csrf_ok(request):
            raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试。")
    if not raw_token:
        raise HTTPException(
            status_code=401,
            detail="缺少刷新令牌，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user, new_refresh, family_id = rotate_refresh_token(session, raw_token)
    except HTTPException as exc:
        record_audit(
            session,
            action="auth.refresh",
            outcome="failure",
            request=request,
            detail={"status": exc.status_code},
        )
        raise
    result = _token_response(
        user, session, response, refresh_token=new_refresh, family_id=family_id
    )
    record_audit(session, action="auth.refresh", user_id=user.id, request=request)
    return result


@router.post("/logout", summary="登出：吊销当前 access 及其刷新链，并清除 HttpOnly Cookie")
def logout(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: Session = Depends(get_session),
) -> dict[str, bool]:
    bearer_token = (
        credentials.credentials
        if credentials is not None and credentials.scheme.lower() == "bearer"
        else ""
    )
    cookie_access = request.cookies.get(ACCESS_COOKIE) or ""
    cookie_refresh = request.cookies.get(REFRESH_COOKIE) or ""
    if not bearer_token and (cookie_access or cookie_refresh) and not csrf_ok(request):
        raise HTTPException(status_code=403, detail="CSRF 校验失败，请刷新页面后重试。")

    token_payload = _read_token_payload(bearer_token or cookie_access)
    try:
        caller_id: int | None = (
            int(token_payload.get("sub", "")) if token_payload else None
        )
    except (TypeError, ValueError):
        caller_id = None

    if payload is not None and payload.refresh_token and caller_id is not None:
        revoke_by_raw_token(session, payload.refresh_token, user_id=caller_id)
    if cookie_refresh:
        # caller 可识别时只允许撤销本人的链；access 已过期时凭 HttpOnly refresh 本身。
        revoke_by_raw_token(session, cookie_refresh, user_id=caller_id)
    if token_payload:
        family_id = str(token_payload.get("fam") or "")
        if family_id and caller_id is not None:
            revoke_refresh_family(session, family_id, user_id=caller_id)
        jti = str(token_payload.get("jti") or "")
        exp = int(token_payload.get("exp") or 0)
        if jti and session.get(RevokedToken, jti) is None:
            session.add(
                RevokedToken(
                    jti=jti,
                    expires_at=datetime.fromtimestamp(exp, tz=UTC),
                )
            )
    session.commit()
    clear_auth_cookies(response)
    record_audit(session, action="auth.logout", user_id=caller_id, request=request)
    return {"ok": True}


@router.post("/logout-all", summary="登出全部设备：吊销所有 refresh 并让现有 access 立即失效")
def logout_all(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    user_id = current_user.id or 0
    result = logout_all_devices(session, current_user)
    clear_auth_cookies(response)
    record_audit(session, action="auth.logout_all", user_id=user_id, request=request)
    return {"ok": True, **result}


@router.get("/me", response_model=UserPublic, summary="我是谁（Bearer token 或 HttpOnly Cookie）")
def me(current_user: User = Depends(get_current_user)) -> UserPublic:
    return UserPublic.model_validate(current_user)


@router.patch("/me", response_model=UserPublic, summary="改自己的用户名")
def update_me(
    payload: UsernameUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> UserPublic:
    if payload.username != current_user.username:
        existing = session.exec(select(User).where(User.username == payload.username)).first()
        if existing:
            raise HTTPException(status_code=409, detail=DUPLICATE_USERNAME)
        current_user.username = payload.username
        session.add(current_user)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail=DUPLICATE_USERNAME) from None
        session.refresh(current_user)
        record_audit(
            session,
            action="auth.username_changed",
            user_id=current_user.id,
            request=request,
        )
    return UserPublic.model_validate(current_user)
