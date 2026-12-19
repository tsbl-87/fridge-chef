"""T-147 临期提醒 API：列表、即将过期、创建提醒、手动标记已查看。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import PantryItem, Reminder, User
from app.services.scheduler import expiring_items

router = APIRouter(prefix="/api/reminders", tags=["reminders"])


class ReminderCreate(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    remind_at: datetime
    ingredient_id: int | None = None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _out(row: Reminder) -> dict[str, Any]:
    return {
        "id": row.id,
        "ingredient_id": row.ingredient_id,
        "text": row.text,
        "remind_at": _as_utc(row.remind_at).isoformat(),
        "sent": row.sent,
    }


@router.get("", summary="我的提醒列表 + 到点提醒 + 即将过期（≤2 天）食材")
def list_reminders(
    limit: int = Query(default=100, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    user_id = current_user.id or 0
    rows = list(
        session.exec(
            select(Reminder)
            .where(Reminder.user_id == user_id)
            .order_by(desc(col(Reminder.remind_at)))
            .limit(limit)
        ).all()
    )
    now_dt = datetime.now(UTC)
    due = [
        _out(row)
        for row in rows
        if not row.sent and _as_utc(row.remind_at) <= now_dt
    ]
    return {
        "reminders": [_out(row) for row in rows],
        "due": due,
        "expiring": expiring_items(session, user_id),
        "generated_at": now_dt.isoformat(),
    }


@router.post("", status_code=201, summary="创建一条提醒（可关联我的食材）")
def create_reminder(
    payload: ReminderCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if payload.ingredient_id is not None:
        ingredient = session.get(PantryItem, payload.ingredient_id)
        if ingredient is None or ingredient.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="关联的食材不存在或不属于你")
    reminder = Reminder(
        user_id=current_user.id or 0,
        ingredient_id=payload.ingredient_id,
        text=payload.text.strip(),
        remind_at=_as_utc(payload.remind_at),
    )
    session.add(reminder)
    session.commit()
    session.refresh(reminder)
    return _out(reminder)


@router.post("/{reminder_id}/done", summary="手动把一条提醒标为已读")
def mark_reminder_done(
    reminder_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    reminder = session.get(Reminder, reminder_id)
    if reminder is None or reminder.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="提醒不存在")
    reminder.sent = True
    session.add(reminder)
    session.commit()
    session.refresh(reminder)
    return _out(reminder)
