"""T-146 自适应 TDEE（FR-30）：最近 14 天体重趋势 + 平均摄入反推，每 7 天校准一次。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlmodel import Session, select

from app.models import MealLog, User, WeightLog
from app.services.fitness import calculate_targets

WINDOW_DAYS = 14
MIN_RECORDED_DAYS = 10
CALIBRATION_INTERVAL = timedelta(days=7)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return value.astimezone(UTC)


def _local_date(value: datetime) -> Any:
    return _as_utc(value).astimezone().date()


def _aggregate(
    session: Session, user: User, now: datetime
) -> dict[str, Any]:
    """汇总 14 天窗口；不修改数据库。"""
    user_id = user.id or 0
    end = _local_date(now)
    start = end - timedelta(days=WINDOW_DAYS - 1)
    meal_logs = [
        log
        for log in session.exec(select(MealLog).where(MealLog.user_id == user_id)).all()
        if start <= _local_date(log.eaten_at) <= end
    ]
    daily: dict[Any, float] = {}
    for log in meal_logs:
        day = _local_date(log.eaten_at)
        daily[day] = daily.get(day, 0.0) + float(log.calories_kcal or 0)
    recorded_days = len(daily)

    weight_logs = [
        row
        for row in session.exec(
            select(WeightLog).where(WeightLog.user_id == user_id)
        ).all()
        if start <= _local_date(row.recorded_at) <= end
    ]
    weight_logs.sort(key=lambda row: (row.recorded_at, row.id or 0))
    return {
        "start": start,
        "end": end,
        "recorded_days": recorded_days,
        "meal_log_count": len(meal_logs),
        "weight_logs": weight_logs,
    }


def calibrate_adaptive_tdee(
    session: Session, user: User, now: datetime | None = None
) -> dict[str, Any]:
    """按 14 天数据校准并落库；数据不足/无档案时回退公式（清空 adaptive）。"""
    now_dt = _as_utc(now or datetime.now(UTC))
    targets = None
    try:
        targets = calculate_targets(
            user.sex or "male",
            int(user.age or 0),
            float(user.height_cm or 0),
            float(user.weight_kg or 0),
            user.activity_level or "sedentary",
            user.goal or "maintain",
        )
    except (TypeError, ValueError):
        targets = None
    if (
        targets is None
        or user.sex is None
        or user.age is None
        or user.height_cm is None
        or user.weight_kg is None
        or user.activity_level is None
    ):
        return {"status": "missing_profile"}

    agg = _aggregate(session, user, now_dt)
    weights = agg["weight_logs"]
    span_days = (
        (_local_date(weights[-1].recorded_at) - _local_date(weights[0].recorded_at)).days + 1
        if len(weights) >= 2
        else 0
    )
    enough = (
        agg["recorded_days"] >= MIN_RECORDED_DAYS
        and span_days >= WINDOW_DAYS
        and len(weights) >= 2
    )
    if not enough:
        user.adaptive_tdee_kcal = None
        user.tdee_confidence = None
        user.tdee_updated_at = now_dt
        session.add(user)
        session.commit()
        return {
            "status": "insufficient",
            "recorded_days": agg["recorded_days"],
            "weight_span_days": span_days,
        }

    avg_intake = sum(
        float(log.calories_kcal or 0)
        for log in session.exec(select(MealLog).where(MealLog.user_id == user.id)).all()
        if agg["start"] <= _local_date(log.eaten_at) <= agg["end"]
    ) / agg["recorded_days"]
    first_weight = float(weights[0].weight_kg)
    last_weight = float(weights[-1].weight_kg)
    deficit_per_day = (first_weight - last_weight) * 7700 / span_days
    estimate = avg_intake + deficit_per_day
    formula_tdee = float(targets["tdee"])
    clamped = min(max(estimate, formula_tdee * 0.8), formula_tdee * 1.2)
    confidence = "high" if agg["recorded_days"] >= WINDOW_DAYS else (
        "medium" if agg["recorded_days"] >= 12 else "low"
    )
    user.adaptive_tdee_kcal = round(clamped, 1)
    user.tdee_confidence = confidence
    user.tdee_updated_at = now_dt
    session.add(user)
    session.commit()
    return {
        "status": "updated",
        "adaptive_tdee_kcal": user.adaptive_tdee_kcal,
        "formula_tdee": round(formula_tdee, 2),
        "estimate_before_clamp": round(estimate, 2),
        "confidence": confidence,
        "recorded_days": agg["recorded_days"],
        "weight_span_days": span_days,
        "clamped": abs(clamped - estimate) > 0.05,
    }


def calibrate_due_users(
    session: Session, now: datetime | None = None
) -> dict[str, int]:
    """给 tdee_updated_at 超过 7 天（或从未校准）的用户跑一次校准。"""
    now_dt = _as_utc(now or datetime.now(UTC))
    counts = {"updated": 0, "insufficient": 0, "missing_profile": 0, "skipped": 0}
    for user in session.exec(select(User)).all():
        last = user.tdee_updated_at
        if last is not None and now_dt - _as_utc(last) < CALIBRATION_INTERVAL:
            counts["skipped"] += 1
            continue
        result = calibrate_adaptive_tdee(session, user, now=now_dt)
        status = str(result.get("status", "skipped"))
        counts[status] = counts.get(status, 0) + 1
    return counts
