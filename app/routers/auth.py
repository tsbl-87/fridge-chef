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
from app.schemas import LoginRequest, RegisterRequest, TokenResponse, UsernameUpdate, UserPublic
from app.security import create_access_token, decode_access_token, hash_password, verify_password
from app.services.rate_limit import client_identity, enforce_rate_limit

router = APIRouter(prefix="/api/auth", tags=["auth"])

DUPLICATE_USERNAME = "用户名已被使用"


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user.id or 0),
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
    return _token_response(user)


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
    return _token_response(user)


@router.post("/logout", summary="登出并吊销当前访问令牌")
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, bool]:
    if credentials is not None:
        payload = decode_access_token(credentials.credentials)
        jti = str(payload.get("jti") or "")
        exp = int(payload.get("exp") or 0)
        if jti and session.get(RevokedToken, jti) is None:
            session.add(
                RevokedToken(
                    jti=jti,
                    expires_at=datetime.fromtimestamp(exp, tz=timezone.utc),
                )
            )
            session.commit()
    return {"ok": True}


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
