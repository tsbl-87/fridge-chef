"""今天练什么：动作库、状态降阶、轻打卡与连续目标。

课程演示用通用健身参考，不诊断、不替代医生或专业教练。所有动作文字与课表均在
``data/workout_library.json``，本模块只负责选择、计时数据和习惯统计。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.models import User, WorkoutCheckin, WorkoutPreference, utcnow

DATA_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "workout_library.json"
ENERGY_LEVELS = {"good", "ok", "tired"}
SORENESS_LEVELS = {"none", "mild", "strong"}
ALLOWED_MINUTES = {10, 15, 30}
VALID_KINDS = {"workout", "rest"}


@lru_cache(maxsize=1)
def load_library() -> dict[str, Any]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def _exercise_index() -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in load_library()["exercises"]}


def list_exercises() -> dict[str, Any]:
    library = load_library()
    exercises = sorted(
        library["exercises"],
        key=lambda item: (["热身", "主训练", "拉伸"].index(item["category"]), item["name"]),
    )
    return {
        "count": len(exercises),
        "categories": ["热身", "主训练", "拉伸"],
        "exercises": exercises,
        "safety": library["safety"],
    }


def resolve_routine(routine_id: str) -> dict[str, Any]:
    library = load_library()
    raw = (library.get("routines") or {}).get(routine_id)
    if raw is None:
        raise KeyError(f"未知训练课：{routine_id}")
    exercises = _exercise_index()
    blocks: list[dict[str, Any]] = []
    total_seconds = 0
    total_sets = 0
    for block in raw["blocks"]:
        items: list[dict[str, Any]] = []
        for entry in block["items"]:
            base = exercises[entry["exercise_id"]]
            work_seconds = int(entry["work_seconds"])
            rest_seconds = int(entry["rest_seconds"])
            sets = int(entry["sets"])
            total_seconds += sets * (work_seconds + rest_seconds)
            total_sets += sets
            items.append(
                {
                    **base,
                    "work_seconds": work_seconds,
                    "rest_seconds": rest_seconds,
                    "sets": sets,
                    "prescription": f"{sets} 组 × {work_seconds} 秒"
                    + (f"，组间休息 {rest_seconds} 秒" if rest_seconds else "，结束后直接进入下一项"),
                }
            )
        blocks.append({"key": block["key"], "name": block["name"], "items": items})
    return {
        "id": routine_id,
        "name": raw["name"],
        "tagline": raw["tagline"],
        "intensity": raw["intensity"],
        "goal_tags": raw["goal_tags"],
        "blocks": blocks,
        "total_seconds": total_seconds,
        "total_minutes": (total_seconds + 59) // 60,
        "total_sets": total_sets,
    }


def _goal_routine(goal: str | None) -> str:
    if goal in {"lose_fat", "lose_weight"}:
        return "fatburn_30"
    if goal in {"gain_muscle", "gain_weight", "body_recomp"}:
        return "strength_30"
    return "daily_30"


def build_daily_plan(
    goal: str | None,
    *,
    energy: str = "ok",
    minutes: int = 30,
    soreness: str = "none",
    has_pain: bool = False,
) -> dict[str, Any]:
    if energy not in ENERGY_LEVELS:
        raise ValueError("energy 只能是 good / ok / tired")
    if soreness not in SORENESS_LEVELS:
        raise ValueError("soreness 只能是 none / mild / strong")
    if minutes not in ALLOWED_MINUTES:
        raise ValueError("minutes 只能是 10 / 15 / 30")
    library = load_library()
    goal_key = goal if goal in library["goal_labels"] else "maintain"
    goal_label = library["goal_labels"][goal_key]
    self_check = {
        "energy": energy,
        "minutes": minutes,
        "soreness": soreness,
        "has_pain": bool(has_pain),
    }
    if has_pain:
        return {
            "kind": "rest",
            "goal": goal_key,
            "goal_label": goal_label,
            "workout": None,
            "self_check": self_check,
            "adapted": True,
            "adaptation_reason": (
                "你标记了疼痛、受伤或胸闷气短等不适：今天先不安排训练。"
                "请休息并观察；若胸痛、眩晕、明显气短或锐痛持续，请及时就医。"
            ),
            "safety": library["safety"],
        }

    base_routine = _goal_routine(goal_key)
    if energy == "tired" or soreness == "strong":
        routine_id = "recovery_10"
        reason = (
            "你说今天有点累或酸痛明显：不硬撑，改做约 10 分钟舒缓恢复，"
            "活动关节和轻柔拉伸，完成也算保持习惯。"
        )
    elif soreness == "mild":
        routine_id = "starter_15" if minutes >= 15 else "recovery_10"
        reason = (
            "你说有轻微酸痛：把强度降下来，做以热身和基础稳定为主的轻启动；"
            "某个动作让酸痛加重就跳过。"
        )
    elif minutes <= 10:
        routine_id = "express_10"
        reason = "今天只留 10 分钟：做一轮完整的轻量全身练习，时间短也算来过。"
    elif minutes <= 15:
        routine_id = "starter_15"
        reason = "今天有 15 分钟：用轻启动版，把热身、基础和拉伸都走一遍。"
    else:
        routine_id = base_routine
        focus = {
            "fatburn_30": "按减脂/减肥目标选的全身循环，强度中等，动作可降阶。",
            "strength_30": "按增肌/增重/塑形目标选的居家力量课，重点是动作稳定和慢速控制。",
            "daily_30": "按保持/日常活力目标选的全身练习，强度不过猛，适合长期坚持。",
        }[routine_id]
        reason = f"按你目前的「{goal_label}」目标、精神不错且有 30 分钟可用：{focus}"

    routine = resolve_routine(routine_id)
    return {
        "kind": "workout",
        "goal": goal_key,
        "goal_label": goal_label,
        "workout": routine,
        "self_check": self_check,
        "adapted": routine_id != base_routine,
        "adaptation_reason": reason,
        "safety": library["safety"],
    }


def _serialize_checkin(row: WorkoutCheckin) -> dict[str, Any]:
    return {
        "date": row.checkin_date.isoformat(),
        "kind": row.kind,
        "workout_id": row.workout_id,
        "workout_name": row.workout_name,
        "minutes": row.minutes,
        "energy_before": row.energy_before,
        "soreness_before": row.soreness_before,
        "completed_items": list(row.completed_items or []),
        "note": row.note,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _preference_defaults() -> dict[str, Any]:
    return {
        "reminder_enabled": False,
        "reminder_time": "19:30",
        "reminder_days": [1, 3, 5],
        "weekly_goal": 3,
    }


def _serialize_preferences(pref: WorkoutPreference | None) -> dict[str, Any]:
    if pref is None:
        return _preference_defaults()
    return {
        "reminder_enabled": bool(pref.reminder_enabled),
        "reminder_time": pref.reminder_time,
        "reminder_days": sorted(int(day) for day in (pref.reminder_days or [])),
        "weekly_goal": int(pref.weekly_goal or 3),
    }


def get_preferences(session: Session, user_id: int) -> WorkoutPreference | None:
    return session.exec(
        select(WorkoutPreference).where(WorkoutPreference.user_id == user_id)
    ).first()


def serialize_preferences(pref: WorkoutPreference | None) -> dict[str, Any]:
    return _serialize_preferences(pref)


def is_fitness_archived(pref: WorkoutPreference | None) -> bool:
    """归档是独立于饮食方向的状态：归档后提醒关闭，训练历史不删除。"""

    return bool(pref is not None and pref.archived_at is not None)


def _fitness_direction(user: User) -> str:
    # 延迟导入，保持 workout_coach 可独立测试，也避免服务模块初始化顺序耦合。
    from app.services.fitness import profile_direction

    return profile_direction(user)


def save_preferences(
    session: Session,
    user: User,
    *,
    reminder_enabled: bool,
    reminder_time: str,
    reminder_days: Sequence[int],
    weekly_goal: int,
) -> WorkoutPreference:
    days = sorted({int(day) for day in reminder_days})
    if not days or any(day < 1 or day > 7 for day in days):
        raise ValueError("提醒日必须是周一到周日的 1–7，至少选一天")
    if not 1 <= int(weekly_goal) <= 7:
        raise ValueError("每周目标需在 1–7 次之间")
    # 路由层用正则校验 HH:MM；服务层再兜底一次，避免绕过。
    try:
        hour_text, minute_text = reminder_time.split(":")
        hour, minute = int(hour_text), int(minute_text)
    except (AttributeError, ValueError):
        raise ValueError("提醒时间格式应为 HH:MM") from None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("提醒时间超出范围")
    normalized_time = f"{hour:02d}:{minute:02d}"
    pref = get_preferences(session, user.id or 0)
    if reminder_enabled:
        if is_fitness_archived(pref):
            raise ValueError("健身已归档，先恢复健身才能开启提醒")
        if _fitness_direction(user) != "fitness":
            raise ValueError("当前不在健身模式，切到健身后才能开启提醒")
    if pref is None:
        pref = WorkoutPreference(user_id=user.id or 0)
    pref.reminder_enabled = bool(reminder_enabled)
    pref.reminder_time = normalized_time
    pref.reminder_days = days
    pref.weekly_goal = int(weekly_goal)
    pref.updated_at = utcnow()
    session.add(pref)
    session.commit()
    session.refresh(pref)
    return pref


def set_fitness_archived(session: Session, user: User, archived: bool) -> WorkoutPreference:
    """归档/恢复健身档案：归档关闭提醒；恢复不自动重新开启，必须用户再次启用。"""

    user_id = user.id or 0
    pref = get_preferences(session, user_id)
    now = utcnow()
    if pref is None:
        pref = WorkoutPreference(user_id=user_id)
    if archived:
        if pref.archived_at is None:
            pref.archived_at = now
        # 归档即刻停掉所有提醒，恢复后仍保持关闭，直到用户重新启用。
        pref.reminder_enabled = False
    else:
        pref.archived_at = None
    pref.updated_at = now
    session.add(pref)
    session.commit()
    session.refresh(pref)
    return pref


def record_checkin(
    session: Session,
    user: User,
    *,
    kind: str = "workout",
    workout_id: str = "",
    minutes: int = 0,
    energy_before: str = "ok",
    soreness_before: str = "none",
    note: str | None = None,
    on: date | None = None,
) -> WorkoutCheckin:
    if kind not in VALID_KINDS:
        raise ValueError("打卡类型只能是 workout 或 rest")
    if energy_before not in ENERGY_LEVELS:
        raise ValueError("能量状态无效")
    if soreness_before not in SORENESS_LEVELS:
        raise ValueError("酸痛状态无效")
    today = on or date.today()
    if kind == "workout":
        routine = resolve_routine(workout_id)  # 不存在时抛 KeyError
        workout_name = routine["name"]
        chosen_minutes = int(minutes or routine["total_minutes"])
        if not 1 <= chosen_minutes <= 180:
            raise ValueError("训练分钟需在 1–180 之间")
    else:
        workout_id = ""
        workout_name = "主动恢复日"
        chosen_minutes = 0
    row = session.exec(
        select(WorkoutCheckin).where(
            WorkoutCheckin.user_id == (user.id or 0),
            WorkoutCheckin.checkin_date == today,
        )
    ).first()
    now = utcnow()
    if row is None:
        row = WorkoutCheckin(user_id=user.id or 0, checkin_date=today)
    row.kind = kind
    row.workout_id = workout_id
    row.workout_name = workout_name
    row.minutes = chosen_minutes
    row.energy_before = energy_before
    row.soreness_before = soreness_before
    row.note = (note or "").strip()[:200] or None
    row.updated_at = now
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _longest_streak(dates: Sequence[date]) -> int:
    if not dates:
        return 0
    unique = sorted(set(dates))
    best = current = 1
    for previous, current_date in zip(unique, unique[1:], strict=False):
        if current_date - previous == timedelta(days=1):
            current += 1
            best = max(best, current)
        else:
            current = 1
    return best


def build_summary(
    session: Session,
    user: User,
    *,
    today: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    today = today or date.today()
    now = now or datetime.now()
    user_id = user.id or 0
    pref = get_preferences(session, user_id)
    preferences = _serialize_preferences(pref)
    rows = list(
        session.exec(
            select(WorkoutCheckin)
            .where(WorkoutCheckin.user_id == user_id)
            .order_by(WorkoutCheckin.checkin_date)
        ).all()
    )
    by_date = {row.checkin_date: row for row in rows}
    today_row = by_date.get(today)
    because_today = today_row is not None
    cursor = today if because_today else today - timedelta(days=1)
    current_streak = 0
    while cursor in by_date:
        current_streak += 1
        cursor -= timedelta(days=1)
    longest_streak = _longest_streak([row.checkin_date for row in rows])
    week_start = today - timedelta(days=today.weekday())
    week_rows = [row for row in rows if week_start <= row.checkin_date <= today]
    weekly_workouts = sum(1 for row in week_rows if row.kind == "workout")
    weekly_rest_days = sum(1 for row in week_rows if row.kind == "rest")
    weekly_minutes = sum(row.minutes for row in week_rows if row.kind == "workout")
    total_workouts = sum(1 for row in rows if row.kind == "workout")
    total_minutes = sum(row.minutes for row in rows if row.kind == "workout")
    weekly_goal = int(preferences["weekly_goal"])
    calendar = []
    for offset in range(13, -1, -1):
        day = today - timedelta(days=offset)
        row = by_date.get(day)
        calendar.append(
            {
                "date": day.isoformat(),
                "weekday": day.isoweekday(),
                "label": f"{day.month}/{day.day}",
                "status": row.kind if row is not None else "none",
                "minutes": row.minutes if row is not None else 0,
                "is_today": day == today,
            }
        )
    earned_badges = [
        {
            "id": "first_step",
            "label": "第一步",
            "earned": total_workouts >= 1,
            "description": "完成第一次训练打卡",
        },
        {
            "id": "streak3",
            "label": "连续 3 天",
            "earned": current_streak >= 3,
            "description": "连续训练或主动恢复 3 天",
        },
        {
            "id": "week_goal",
            "label": "本周达标",
            "earned": weekly_workouts >= weekly_goal,
            "description": f"本周完成 {weekly_goal} 次训练",
        },
        {
            "id": "minutes100",
            "label": "累计 100 分钟",
            "earned": total_minutes >= 100,
            "description": "训练累计满 100 分钟",
        },
    ]

    direction = _fitness_direction(user)
    archived = is_fitness_archived(pref)
    in_fitness_context = direction == "fitness" and not archived
    stored_enabled = bool(preferences["reminder_enabled"])
    enabled = stored_enabled and in_fitness_context
    suppressed_reason: str | None = None
    if archived:
        suppressed_reason = "archived"
    elif not stored_enabled:
        suppressed_reason = "disabled"
    elif direction != "fitness":
        suppressed_reason = "outside_fitness"
    reminder_days = set(int(day) for day in preferences["reminder_days"])
    try:
        hh, mm = (int(part) for part in preferences["reminder_time"].split(":"))
        scheduled_time = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    except (ValueError, TypeError):
        scheduled_time = now.replace(hour=19, minute=30, second=0, microsecond=0)
    scheduled_today = enabled and today.isoweekday() in reminder_days
    due = bool(scheduled_today and today_row is None and now >= scheduled_time)
    missed_scheduled = 0
    if enabled:
        start_counting = today - timedelta(days=7)
        if pref is not None and pref.created_at is not None:
            created_day = pref.created_at.date()
            start_counting = max(start_counting, created_day)
        for back in range(1, 8):
            day = today - timedelta(days=back)
            if day < start_counting:
                continue
            if day.isoweekday() in reminder_days and day not in by_date:
                missed_scheduled += 1
    next_scheduled: datetime | None = None
    if enabled:
        for ahead in range(0, 8):
            day = today + timedelta(days=ahead)
            if day.isoweekday() not in reminder_days:
                continue
            if day == today and (today_row is not None or now > scheduled_time):
                continue
            candidate = datetime.combine(day, scheduled_time.time())
            if candidate > now:
                next_scheduled = candidate
                break
    reminder_message = ""
    if enabled and today_row is None:
        if due:
            reminder_message = "到点啦：今天还没打卡。哪怕只做 10 分钟也算。"
        elif missed_scheduled > 0:
            reminder_message = (
                f"你有 {missed_scheduled} 个计划日没打卡，今天回来动一动就行，不用补课。"
            )
    elif enabled and today_row is not None:
        reminder_message = "今天已打卡，辛苦啦。"
    reminder = {
        "enabled": enabled,
        "preference_enabled": stored_enabled,
        "time": preferences["reminder_time"],
        "days": preferences["reminder_days"],
        "scheduled_today": scheduled_today,
        "due": due,
        "missed_scheduled": missed_scheduled,
        "next_at": next_scheduled.isoformat(timespec="minutes") if next_scheduled else None,
        "message": reminder_message,
        "banner": bool(enabled and today_row is None and (due or missed_scheduled > 0)),
        "suppressed_reason": suppressed_reason,
    }
    lifecycle = {
        "direction": direction,
        "archived": archived,
        "archived_at": pref.archived_at.isoformat() if pref and pref.archived_at else None,
        "in_fitness": in_fitness_context,
        "reminder_allowed": in_fitness_context,
    }
    return {
        "date": today.isoformat(),
        "goal": user.goal or "maintain",
        "today_checkin": _serialize_checkin(today_row) if today_row is not None else None,
        "stats": {
            "current_streak": current_streak,
            "longest_streak": longest_streak,
            "weekly_workouts": weekly_workouts,
            "weekly_rest_days": weekly_rest_days,
            "weekly_minutes": weekly_minutes,
            "weekly_goal": weekly_goal,
            "total_workouts": total_workouts,
            "total_minutes": total_minutes,
            "badges_earned": sum(1 for badge in earned_badges if badge["earned"]),
        },
        "calendar": calendar,
        "badges": earned_badges,
        "preferences": preferences,
        "reminder": reminder,
        "lifecycle": lifecycle,
    }
