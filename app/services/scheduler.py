"""T-147 临期/到期提醒扫描：到点的 Reminder 标记 sent；临期食材（≤2 天）列表。"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlmodel import Session, col, select

from app.models import PantryItem, Reminder


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def mark_due_reminders(session: Session, *, now: datetime | None = None) -> list[Reminder]:
    """把 remind_at 已到、尚未发送的提醒标 sent=True，返回标记的列表（幂等）。"""
    now_dt = _as_utc(now or datetime.now(UTC))
    rows = list(
        session.exec(
            select(Reminder)
            .where(Reminder.sent == False)  # noqa: E712
            .order_by(col(Reminder.remind_at))
        ).all()
    )
    due = [row for row in rows if _as_utc(row.remind_at) <= now_dt]
    for row in due:
        row.sent = True
        session.add(row)
    if due:
        session.commit()
    return due


def expiring_items(
    session: Session,
    user_id: int,
    *,
    today: date | None = None,
    within_days: int = 2,
) -> list[dict[str, Any]]:
    """返回当前用户 expires_at <= today+2 的食材（含已过期），按到期日排序。"""
    base = today or date.today()
    threshold = base + timedelta(days=within_days)
    rows = list(
        session.exec(select(PantryItem).where(PantryItem.user_id == user_id)).all()
    )
    expiring = [
        {
            "id": row.id,
            "name": row.name,
            "quantity": row.quantity,
            "unit": row.unit,
            "category": row.category,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "days_left": (row.expires_at - base).days if row.expires_at else None,
        }
        for row in rows
        if row.expires_at is not None and row.expires_at <= threshold
    ]
    expiring.sort(key=lambda item: (item["expires_at"] or "", item["id"] or 0))
    return expiring
