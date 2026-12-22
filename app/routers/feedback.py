"""T-158 回答质量反馈：用户在聊天里对回答点赞/点踩（线上质量监控信号）。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import AuditEvent, ChatMessage, User
from app.services.audit import record_audit
from app.services.metrics import metrics

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

HELPFUL = "feedback.helpful"
UNHELPFUL = "feedback.unhelpful"


class FeedbackIn(BaseModel):
    helpful: bool = Field(description="这条回答有帮助=true，没有帮助=false")
    message_id: int | None = Field(default=None, description="可选的助手 ChatMessage id（必须是自己的）")
    reason: str | None = Field(
        default=None,
        max_length=120,
        description="可选：点踩原因，如「事实不准」「不合口味」「太长」「听不懂」",
    )


@router.post("", status_code=201, summary="对助手回答点赞/点踩（质量监控信号，可关联一条自己的聊天消息）")
def create_feedback(
    payload: FeedbackIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    user_id = current_user.id or 0
    if payload.message_id is not None:
        message = session.get(ChatMessage, payload.message_id)
        if message is None or message.user_id != user_id:
            raise HTTPException(status_code=404, detail="聊天消息不存在或不属于你")
    action = HELPFUL if payload.helpful else UNHELPFUL
    detail: dict[str, Any] = {}
    if payload.message_id is not None:
        detail["message_id"] = payload.message_id
    if payload.reason and payload.reason.strip():
        detail["reason"] = payload.reason.strip()[:120]
    record_audit(
        session,
        action=action,
        user_id=user_id,
        request=request,
        detail=detail or None,
    )
    metrics.record_feedback(payload.helpful)
    return {"ok": True, "helpful": payload.helpful, "message_id": payload.message_id}


@router.get("/summary", summary="我给出的回答反馈计数")
def feedback_summary(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, int]:
    rows = list(
        session.exec(
            select(AuditEvent.action).where(
                AuditEvent.user_id == (current_user.id or 0),
                col(AuditEvent.action).in_([HELPFUL, UNHELPFUL]),
            )
        ).all()
    )
    counts = Counter(rows)
    return {
        "helpful": int(counts.get(HELPFUL, 0)),
        "unhelpful": int(counts.get(UNHELPFUL, 0)),
        "total": len(rows),
    }
