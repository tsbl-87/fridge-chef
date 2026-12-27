"""医疗提醒范围：默认关闭、仅医疗方向可开启、归档即停、恢复需重申。

这里的“提醒”指每周一次的风险复盘提示（以及报告页里的风险摘要）。
每餐风险校验与急症红旗是用户主动记录/提问时的即时安全反馈，不纳入此开关。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlmodel import Session, select

from app.models import MedicalPreference, User, utcnow
from app.services.medical_rules import CHRONIC_TAGS

WEEKDAY_LABELS = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}


def _defaults() -> dict[str, Any]:
    return {
        "reminder_enabled": False,
        "reminder_time": "09:00",
        "reminder_weekday": 1,
        "last_acknowledged_on": None,
    }


def serialize_preferences(pref: MedicalPreference | None) -> dict[str, Any]:
    if pref is None:
        return _defaults()
    return {
        "reminder_enabled": bool(pref.reminder_enabled),
        "reminder_time": pref.reminder_time,
        "reminder_weekday": int(pref.reminder_weekday or 1),
        "last_acknowledged_on": pref.last_acknowledged_on.isoformat()
        if pref.last_acknowledged_on
        else None,
    }


def get_preferences(session: Session, user_id: int) -> MedicalPreference | None:
    return session.exec(
        select(MedicalPreference).where(MedicalPreference.user_id == user_id)
    ).first()


def is_archived(pref: MedicalPreference | None) -> bool:
    return bool(pref is not None and pref.archived_at is not None)


def _medical_direction(user: User) -> str:
    from app.services.fitness import profile_direction

    return profile_direction(user)


def _parse_time(value: str) -> tuple[int, int]:
    try:
        hour_text, minute_text = value.split(":")
        hour, minute = int(hour_text), int(minute_text)
    except (AttributeError, ValueError):
        raise ValueError("提醒时间格式应为 HH:MM") from None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("提醒时间超出范围")
    return hour, minute


def save_preferences(
    session: Session,
    user: User,
    *,
    reminder_enabled: bool,
    reminder_time: str,
    reminder_weekday: int,
) -> MedicalPreference:
    hour, minute = _parse_time(reminder_time)
    if not 1 <= int(reminder_weekday) <= 7:
        raise ValueError("提醒日必须是周一到周日的 1–7")
    pref = get_preferences(session, user.id or 0)
    if reminder_enabled:
        if is_archived(pref):
            raise ValueError("医疗档案已归档，先恢复医疗档案才能开启提醒")
        if _medical_direction(user) != "medical":
            raise ValueError("当前不在医疗方向，切到医疗健康后才能开启提醒")
    if pref is None:
        pref = MedicalPreference(user_id=user.id or 0)
    pref.reminder_enabled = bool(reminder_enabled)
    pref.reminder_time = f"{hour:02d}:{minute:02d}"
    pref.reminder_weekday = int(reminder_weekday)
    pref.updated_at = utcnow()
    session.add(pref)
    session.commit()
    session.refresh(pref)
    return pref


def set_medical_archived(session: Session, user: User, archived: bool) -> MedicalPreference:
    user_id = user.id or 0
    pref = get_preferences(session, user_id)
    now = utcnow()
    if pref is None:
        pref = MedicalPreference(user_id=user_id)
    if archived:
        if pref.archived_at is None:
            pref.archived_at = now
        pref.reminder_enabled = False
        pref.last_acknowledged_on = None
    else:
        pref.archived_at = None
    pref.updated_at = now
    session.add(pref)
    session.commit()
    session.refresh(pref)
    return pref


def acknowledge_reminder(
    session: Session, user: User, *, today: date | None = None
) -> MedicalPreference:
    pref = get_preferences(session, user.id or 0)
    if pref is None or not pref.reminder_enabled or is_archived(pref):
        raise ValueError("当前没有可确认的医疗提醒")
    if _medical_direction(user) != "medical":
        raise ValueError("当前不在医疗方向，没有医疗提醒可确认")
    pref.last_acknowledged_on = today or datetime.now().astimezone().date()
    pref.updated_at = utcnow()
    session.add(pref)
    session.commit()
    session.refresh(pref)
    return pref


def _review_message(session: Session, user: User, today: date) -> tuple[str, dict[str, Any] | None]:
    from app.services.medical_rules import build_risk_review

    review = build_risk_review(session, user, end_day=today)
    exceeded = review.get("exceeded_days") or {}
    labels = {
        "added_sugar_g": "添加糖",
        "sodium_mg": "钠",
        "purine_mg": "嘌呤",
        "fat_g": "脂肪",
    }
    parts = [
        f"{labels[key]}超限 {int(exceeded.get(key) or 0)} 天"
        for key in ("added_sugar_g", "sodium_mg", "purine_mg", "fat_g")
        if exceeded.get(key)
    ]
    detail = {"exceeded_days": exceeded, "active_tags": bool(review.get("enabled"))}
    if parts:
        message = (
            "本周医疗提醒：最近 7 天"
            + "、".join(parts)
            + "。打开本页查看风险复盘和饮食建议；这是一般饮食参考，不替代医生。"
        )
    elif review.get("enabled"):
        message = "本周医疗提醒：最近 7 天没有触发慢病上限超限，继续保持；记录不足的天数不代表饮食安全。"
    else:
        message = "本周医疗提醒：还没有选择病例情况；先补充病例，才能生成针对性的风险复盘。"
    return message, detail


def build_case_reminders(user: User) -> dict[str, Any]:
    """按病例里的慢病标签和医嘱说明生成提醒，不再依赖每周时间表。"""
    selected = set(user.chronic_tags or [])
    items: list[dict[str, str]] = []
    for tag, meta in CHRONIC_TAGS.items():
        if tag not in selected:
            continue
        items.append({
            "source": "chronic_tag",
            "tag": tag,
            "label": str(meta.get("label") or tag),
            "text": str(meta.get("focus") or ""),
        })
    notes = str(user.medical_notes or "").strip()
    if notes:
        items.append({
            "source": "medical_notes",
            "label": "病例 / 医嘱说明",
            "text": notes,
        })
    return {
        "available": bool(items),
        "count": len(items),
        "notes": notes,
        "items": items,
    }


def build_summary(
    session: Session,
    user: User,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now().astimezone()
    today = now.date()
    pref = get_preferences(session, user.id or 0)
    preferences = serialize_preferences(pref)
    direction = _medical_direction(user)
    archived = is_archived(pref)
    in_medical = direction == "medical" and not archived
    stored_enabled = bool(preferences["reminder_enabled"])
    active = stored_enabled and in_medical
    hour, minute = _parse_time(preferences["reminder_time"])
    scheduled_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    weekday = int(preferences["reminder_weekday"])
    scheduled_today = active and today.isoweekday() == weekday
    acknowledged_today = bool(
        pref is not None and pref.last_acknowledged_on is not None and pref.last_acknowledged_on == today
    )
    due = bool(scheduled_today and now >= scheduled_time and not acknowledged_today)
    message = ""
    detail: dict[str, Any] | None = None
    if due:
        message, detail = _review_message(session, user, today)
    next_scheduled: datetime | None = None
    if active:
        for ahead in range(0, 8):
            day = today + timedelta(days=ahead)
            if day.isoweekday() != weekday:
                continue
            candidate = now.replace(
                year=day.year, month=day.month, day=day.day,
                hour=hour, minute=minute, second=0, microsecond=0,
            )
            if candidate <= now or (day == today and acknowledged_today):
                continue
            next_scheduled = candidate
            break
    suppressed_reason: str | None = None
    if archived:
        suppressed_reason = "archived"
    elif not stored_enabled:
        suppressed_reason = "disabled"
    elif direction != "medical":
        suppressed_reason = "outside_medical"
    elif scheduled_today and now >= scheduled_time and acknowledged_today:
        suppressed_reason = "acknowledged"
    reminder = {
        "enabled": active,
        "preference_enabled": stored_enabled,
        "time": preferences["reminder_time"],
        "weekday": weekday,
        "weekday_label": WEEKDAY_LABELS[weekday],
        "scheduled_today": scheduled_today,
        "due": due,
        "banner": due,
        "message": message,
        "next_at": next_scheduled.isoformat(timespec="minutes") if next_scheduled else None,
        "suppressed_reason": suppressed_reason,
        "review": detail,
    }
    lifecycle = {
        "direction": direction,
        "archived": archived,
        "archived_at": pref.archived_at.isoformat() if pref and pref.archived_at else None,
        "in_medical": in_medical,
        "reminder_allowed": in_medical,
    }
    return {
        "date": today.isoformat(),
        "preferences": preferences,
        "reminder": reminder,
        "case_reminders": build_case_reminders(user),
        "lifecycle": lifecycle,
    }
