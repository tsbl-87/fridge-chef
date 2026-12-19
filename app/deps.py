"""FastAPI 依赖：从 Bearer token 取当前用户（T-09）。"""

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app.database import get_session
from app.models import RevokedToken, User
from app.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="未登录或 token 无效",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: Session = Depends(get_session),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        payload = decode_access_token(credentials.credentials)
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
    return user
