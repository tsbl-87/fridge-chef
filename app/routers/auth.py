"""账号：注册 / 登录 / 我（T-09，FR-01）。"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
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
    refresh_token: str | None = None,
    family_id: str | None = None,
) -> TokenResponse:
    if refresh_token is None:
        refresh_token, family_id = issue_refresh_token(session, user.id or 0)
    return TokenResponse(
        access_token=create_access_token(
            user.id or 0,
            token_version=int(user.token_version or 0),
            family_id=family_id,
        ),
        refresh_token=refresh_token,
        user=UserPublic.model_validate(user),
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="注册（用户名自己填，1–20 字，允许单字）",
)
def register(
    payload: RegisterRequest,
    request: Request,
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
    return _token_response(user, session)


@router.post("/login", response_model=TokenResponse, summary="登录")
def login(
    payload: LoginRequest,
    request: Request,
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
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    return _token_response(user, session)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="用刷新令牌换新 access + 新 refresh（轮换；旧令牌复用会撤销整条会话链）",
)
def refresh_tokens(
    payload: RefreshRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> TokenResponse:
    enforce_rate_limit(
        "auth-refresh",
        client_identity(request),
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    user, new_refresh, family_id = rotate_refresh_token(session, payload.refresh_token)
    return _token_response(
        user, session, refresh_token=new_refresh, family_id=family_id
    )


@router.post("/logout", summary="登出并吊销当前访问令牌及其刷新令牌轮换链")
def logout(
    payload: LogoutRequest | None = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, bool]:
    user_id = current_user.id or 0
    if payload is not None and payload.refresh_token:
        revoke_by_raw_token(session, user_id, payload.refresh_token)
    if credentials is not None:
        token_payload = decode_access_token(credentials.credentials)
        family_id = str(token_payload.get("fam") or "")
        if family_id:
            # access token 自带 fam：即使旧客户端没带 refresh_token，也能撤销本会话的刷新链。
            revoke_refresh_family(session, family_id, user_id=user_id)
        jti = str(token_payload.get("jti") or "")
        exp = int(token_payload.get("exp") or 0)
        if jti and session.get(RevokedToken, jti) is None:
            session.add(
                RevokedToken(
                    jti=jti,
                    expires_at=datetime.fromtimestamp(exp, tz=timezone.utc),
                )
            )
    session.commit()
    return {"ok": True}


@router.post("/logout-all", summary="登出全部设备：吊销所有 refresh 并让现有 access 立即失效")
def logout_all(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    result = logout_all_devices(session, current_user)
    return {"ok": True, **result}


@router.get("/me", response_model=UserPublic, summary="我是谁（需要 Bearer token）")
def me(current_user: User = Depends(get_current_user)) -> UserPublic:
    return UserPublic.model_validate(current_user)


@router.patch("/me", response_model=UserPublic, summary="改自己的用户名")
def update_me(
    payload: UsernameUpdate,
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
    return UserPublic.model_validate(current_user)
