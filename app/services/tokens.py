"""刷新令牌生命周期：签发、轮换、复用检测、登出全部设备与过期清理。

- 刷新令牌是不透明随机串，数据库只存 SHA-256；客户端只拿到原始串。
- 每次刷新都轮换：旧令牌 used_at 置位并生成同 family 的新令牌。
- 已轮换的旧令牌再次出现 = 复用（可能泄露）→ 撤销整个 family。
- 登出全部设备：撤销该用户所有刷新令牌 + User.token_version + 1，
  旧 access token 的 ver 与用户当前版本不符即失效。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, update
from sqlmodel import Session, col, select

from app.config import settings
from app.models import RefreshToken, RevokedToken, User, utcnow
from app.security import hash_refresh_token, new_refresh_token


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _invalid_refresh(detail: str) -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def issue_refresh_token(
    session: Session, user_id: int, *, family_id: str | None = None
) -> tuple[str, str]:
    """签发一个新刷新令牌（新 family 或沿用轮换链），返回 (原始串, family_id)。"""
    now = utcnow()
    raw = new_refresh_token()
    chain = family_id or uuid4().hex
    session.add(
        RefreshToken(
            user_id=user_id,
            family_id=chain,
            token_hash=hash_refresh_token(raw),
            created_at=now,
            expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    session.commit()
    return raw, chain


def revoke_refresh_family(
    session: Session,
    family_id: str,
    *,
    user_id: int | None = None,
    now: datetime | None = None,
) -> int:
    current = now or utcnow()
    conditions = [
        col(RefreshToken.family_id) == family_id,
        col(RefreshToken.revoked_at).is_(None),
    ]
    if user_id is not None:
        conditions.append(col(RefreshToken.user_id) == user_id)
    result = session.exec(
        update(RefreshToken).where(*conditions).values(revoked_at=current)
    )
    return int(result.rowcount or 0)


def revoke_all_refresh_tokens(
    session: Session, user_id: int, *, now: datetime | None = None
) -> int:
    current = now or utcnow()
    result = session.exec(
        update(RefreshToken)
        .where(
            col(RefreshToken.user_id) == user_id,
            col(RefreshToken.revoked_at).is_(None),
        )
        .values(revoked_at=current)
    )
    return int(result.rowcount or 0)


def _revoke_after_reuse(session: Session, row: RefreshToken, now: datetime) -> None:
    """复用 = 可能泄露：撤销整条 family，并让该用户所有现有 access token 立即失效。"""
    revoke_refresh_family(session, row.family_id, now=now)
    user = session.get(User, row.user_id)
    if user is not None:
        user.token_version = int(user.token_version or 0) + 1
        session.add(user)
    session.commit()


def rotate_refresh_token(session: Session, raw_token: str) -> tuple[User, str, str]:
    """用刷新令牌换新的 (user, 新刷新令牌, family_id)；旧令牌只能成功使用一次。"""
    now = utcnow()
    token_hash = hash_refresh_token(raw_token)
    row = session.exec(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    ).first()
    if row is None:
        raise _invalid_refresh("刷新令牌无效，请重新登录")
    if row.used_at is not None:
        # 已轮换的旧令牌被再次使用：判定为泄露，撤销整条轮换链与全部 access token。
        _revoke_after_reuse(session, row, now)
        raise _invalid_refresh("刷新令牌已被使用，请重新登录")
    if row.revoked_at is not None or _as_utc(row.expires_at) <= now:
        raise _invalid_refresh("刷新令牌已失效，请重新登录")

    # 原子占用：并发的两个 refresh 只有一个能把 used_at 从 NULL 改成 now。
    claimed = session.exec(
        update(RefreshToken)
        .where(col(RefreshToken.id) == row.id, col(RefreshToken.used_at).is_(None))
        .values(used_at=now)
    )
    if int(claimed.rowcount or 0) != 1:
        _revoke_after_reuse(session, row, now)
        raise _invalid_refresh("刷新令牌已被使用，请重新登录")

    new_raw = new_refresh_token()
    new_hash = hash_refresh_token(new_raw)
    session.add(
        RefreshToken(
            user_id=row.user_id,
            family_id=row.family_id,
            token_hash=new_hash,
            created_at=now,
            expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    session.exec(
        update(RefreshToken)
        .where(col(RefreshToken.id) == row.id)
        .values(replaced_by_hash=new_hash)
    )
    user = session.get(User, row.user_id)
    if user is None:
        session.rollback()
        raise _invalid_refresh("账号不存在")
    session.commit()
    return user, new_raw, row.family_id


def revoke_by_raw_token(
    session: Session, raw_token: str, *, user_id: int | None = None
) -> int:
    """撤销给定刷新令牌所在的整条轮换链。

    user_id 不为 None 时仅允许本人（登出时防拿别人的 refresh 撤销对方会话）；
    为 None 用于「只有 Cookie 里的 refresh、access 已过期」的登出场景——
    持有原始令牌本身即证明。
    """
    row = session.exec(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(raw_token)
        )
    ).first()
    if row is None or (user_id is not None and row.user_id != user_id):
        return 0
    return revoke_refresh_family(session, row.family_id)


def logout_all_devices(session: Session, user: User) -> dict[str, int]:
    """吊销该用户所有刷新令牌并让所有现有 access token 立即失效。"""
    user.token_version = int(user.token_version or 0) + 1
    session.add(user)
    revoked = revoke_all_refresh_tokens(session, user.id or 0)
    session.commit()
    return {"revoked_refresh_tokens": revoked, "token_version": user.token_version}


def cleanup_expired_tokens(session: Session, *, now: datetime | None = None) -> dict[str, int]:
    """删掉已过期的 access 撤销记录与刷新令牌；返回删除条数。"""
    current = now or utcnow()
    revoked = session.exec(
        delete(RevokedToken).where(col(RevokedToken.expires_at) < current)
    )
    refreshed = session.exec(
        delete(RefreshToken).where(col(RefreshToken.expires_at) < current)
    )
    session.commit()
    return {
        "revoked_access_tokens": int(revoked.rowcount or 0),
        "refresh_tokens": int(refreshed.rowcount or 0),
    }
