"""今天怎么管：按已选慢病标签生成每日小行动，结合今日饮食上限与轻打卡。

只做通用的日常饮食自我管理，不诊断、不开药、不调整药物、不提供个体化处方。
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.models import MedicalActionCheckin, User, utcnow
from app.services.diet_stats import meal_logs_for_day
from app.services.medical_rules import (
    CHRONIC_TAGS,
    MEDICAL_DISCLAIMER,
    build_risk_review,
    day_limits,
    day_totals,
    evaluate_day_totals,
)

DATA_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "medical_actions.json"
NUTRIENT_KEYS = ("sodium_mg", "added_sugar_g", "purine_mg", "fat_g")
NUTRIENT_LABELS = {
    "sodium_mg": "钠",
    "added_sugar_g": "添加糖",
    "purine_mg": "嘌呤（估算）",
    "fat_g": "脂肪",
}


@lru_cache(maxsize=1)
def _catalog() -> dict[str, Any]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def _all_action_index() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for tag, items in _catalog()["tags"].items():
        for item in items:
            out[item["id"]] = {**item, "tag": tag, "tag_label": CHRONIC_TAGS[tag]["label"]}
    return out


def _active_tags(user: User) -> list[str]:
    selected = set(user.chronic_tags or [])
    return [tag for tag in CHRONIC_TAGS if tag in selected]


def select_actions(tags: list[str], limit: int = 4) -> list[dict[str, Any]]:
    """按固定病种顺序取对应动作，最多 4 项，保证同一天行动稳定、不堆任务。"""

    actions: list[dict[str, Any]] = []
    seen: set[str] = set()
    by_tag = _catalog()["tags"]
    for tag in tags:
        for item in by_tag.get(tag, []):
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            actions.append({**item, "tag": tag, "tag_label": CHRONIC_TAGS[tag]["label"]})
            if len(actions) >= limit:
                return actions
    return actions


def _get_checkin(session: Session, user_id: int, day: date) -> MedicalActionCheckin | None:
    return session.exec(
        select(MedicalActionCheckin).where(
            MedicalActionCheckin.user_id == user_id,
            MedicalActionCheckin.checkin_date == day,
        )
    ).first()


def _serialize_checkin(row: MedicalActionCheckin | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "date": row.checkin_date.isoformat(),
        "action_ids": list(row.action_ids or []),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def build_today(
    session: Session, user: User, *, today: date | None = None
) -> dict[str, Any]:
    from app.services.fitness import profile_direction

    today = today or date.today()
    direction = profile_direction(user)
    active = direction == "medical"
    tags = _active_tags(user)
    actions = select_actions(tags) if active else []
    logs = meal_logs_for_day(session, user.id or 0, today) if active else []
    totals = day_totals(logs)
    limits = day_limits(user)
    flags = evaluate_day_totals(user, totals) if active else []
    row = _get_checkin(session, user.id or 0, today)
    stored_ids = set(row.action_ids or []) if row is not None else set()
    completed_current = [item["id"] for item in actions if item["id"] in stored_ids]
    checkin = _serialize_checkin(row)
    if checkin is not None:
        checkin["completed_count"] = len(completed_current)
        checkin["total_count"] = len(actions)
    week_start = today - timedelta(days=6)
    week_rows = list(
        session.exec(
            select(MedicalActionCheckin).where(
                MedicalActionCheckin.user_id == (user.id or 0),
                MedicalActionCheckin.checkin_date >= week_start,
                MedicalActionCheckin.checkin_date <= today,
            )
        ).all()
    )
    week_map = {r.checkin_date: r for r in week_rows}
    week_days = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        r = week_map.get(day)
        count = len(set(r.action_ids or [])) if r is not None else 0
        week_days.append({"date": day.isoformat(), "label": f"{day.month}/{day.day}", "completed": count > 0, "count": count})
    week = {
        "days": week_days,
        "completed_days": sum(1 for day in week_days if day["completed"]),
    }
    recent = build_risk_review(session, user, end_day=today) if active and tags else None
    if not active:
        status = "inactive"
        message = "当前不在医疗健康方向；切到医疗健康后，今天的小行动才会启用。"
    elif not tags:
        status = "no_tags"
        message = "先在下方勾选医生确认过的慢病情况并保存，才会生成属于你的每日小行动。"
    elif flags:
        status = "attention"
        message = f"今天有 {len(flags)} 条饮食上限提醒；先看今日状态，再选一项最容易做到的小行动。"
    elif not logs:
        status = "no_logs"
        message = "今天还没有饮食记录；先记一餐，才能按你的参考上限看今天的摄入。"
    elif len(completed_current) == len(actions):
        status = "done"
        message = "今天的行动都完成了，做得不错；记得按医嘱规律复诊和用药。"
    else:
        status = "within_limits"
        message = f"今天已记录 {len(logs)} 餐，目前没有触发慢病上限提醒；每天做到一小项就算进步。"
    return {
        "date": today.isoformat(),
        "active": active,
        "tags": tags,
        "tag_labels": [CHRONIC_TAGS[tag]["label"] for tag in tags],
        "actions": actions,
        "checkin": checkin,
        "progress": {"completed": len(completed_current), "total": len(actions)},
        "today": {
            "meal_count": len(logs),
            "totals": {key: totals.get(key, 0) for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "added_sugar_g", "sodium_mg", "purine_mg")},
            "limits": {key: limits.get(key) for key in NUTRIENT_KEYS},
            "flags": flags,
        },
        "week": week,
        "recent_exceeded": (recent or {}).get("exceeded_days", {}) if recent else {},
        "status": status,
        "message": message,
        "notice": _catalog()["notice"],
        "disclaimer": MEDICAL_DISCLAIMER,
    }


def save_checkin(
    session: Session, user: User, action_ids: list[str], *, today: date | None = None
) -> dict[str, Any]:
    from app.services.fitness import profile_direction

    if profile_direction(user) != "medical":
        raise ValueError("当前不在医疗健康方向，不能记录今日医疗行动")
    day = today or date.today()
    ids = list(dict.fromkeys(str(value).strip() for value in action_ids if str(value).strip()))
    allowed = {item["id"] for item in select_actions(_active_tags(user))}
    if any(value not in _all_action_index() for value in ids):
        raise ValueError("包含未知的医疗行动")
    if any(value not in allowed for value in ids):
        raise ValueError("该行动不属于今天为你生成的行动")
    row = _get_checkin(session, user.id or 0, day)
    if row is None:
        row = MedicalActionCheckin(user_id=user.id or 0, checkin_date=day)
    row.action_ids = ids
    row.updated_at = utcnow()
    session.add(row)
    session.commit()
    session.refresh(row)
    return build_today(session, user, today=day)
