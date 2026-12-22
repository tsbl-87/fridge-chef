"""敏感个人信息单独同意（PIPL §29/§30）：状态查询、授予与撤回。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user
from app.models import User, utcnow
from app.services.audit import record_audit

router = APIRouter(prefix="/api/consent", tags=["consent"])

SENSITIVE_CONSENT_VERSION = "fridgechef-sensitive-2026-12-22-v1"
SENSITIVE_CONSENT_TEXT = (
    "我已阅读并同意 FridgeChef 处理我的健康档案、过敏原、慢病标签、饮食/体重记录等"
    "敏感个人信息，用于饮食管理、过敏/慢病安全过滤与个性化推荐。我了解这些信息"
    "属于敏感个人信息，可随时撤回同意；撤回不影响撤回前的处理。"
)


class ConsentIn(BaseModel):
    granted: bool


def consent_status(user: User) -> dict[str, Any]:
    granted = bool(
        user.sensitive_consent_version == SENSITIVE_CONSENT_VERSION and user.sensitive_consent_at
    )
    return {
        "type": "sensitive_personal_information",
        "policy_version": SENSITIVE_CONSENT_VERSION,
        "granted": granted,
        "granted_at": user.sensitive_consent_at.isoformat() if user.sensitive_consent_at else None,
        "consent_text": SENSITIVE_CONSENT_TEXT,
    }


@router.get("/sensitive", summary="我的敏感个人信息单独同意状态")
def get_sensitive_consent(current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    return consent_status(current_user)


@router.post("/sensitive", summary="授予或撤回敏感个人信息单独同意")
def set_sensitive_consent(
    payload: ConsentIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if payload.granted:
        current_user.sensitive_consent_version = SENSITIVE_CONSENT_VERSION
        current_user.sensitive_consent_at = utcnow()
        action = "privacy.sensitive_consent_granted"
    else:
        current_user.sensitive_consent_version = None
        current_user.sensitive_consent_at = None
        action = "privacy.sensitive_consent_revoked"
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    record_audit(
        session,
        action=action,
        user_id=current_user.id,
        request=request,
        detail={"version": SENSITIVE_CONSENT_VERSION},
    )
    return consent_status(current_user)
