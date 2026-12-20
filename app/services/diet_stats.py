"""饮食统计：今日进度、日均均衡度、月报与慢病/运动联动。"""

from __future__ import annotations

import calendar
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import desc
from sqlmodel import Session, col, select

from app.models import MealLog, User
from app.services.fitness import profile_direction, targets_for_day_type, targets_for_user
from app.services.food_nutrition import GROUP_LABELS
from app.services.medical_rules import (
    MEDICAL_DISCLAIMER,
    build_risk_review,
    day_limits,
    day_totals,
    exercise_burn_for_day,
    extreme_diet_warnings,
)

EXERCISE_PROTEIN_BONUS_PER_100KCAL = 3.0


def local_day(value: datetime) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return value.astimezone(UTC).astimezone().date()


def day_bounds_utc(day: date) -> tuple[datetime, datetime]:
    """把本地自然日转成 UTC [start, end) 半开区间，供 SQL 下推（不拉全表）。"""
    local_tz = datetime.now().astimezone().tzinfo
    start_local = datetime.combine(day, time.min, tzinfo=local_tz)
    return start_local.astimezone(UTC), (start_local + timedelta(days=1)).astimezone(UTC)


def meal_logs_for_range(session: Session, user_id: int, start: date, end: date) -> list[MealLog]:
    """查询含首尾两天的本地日期区间；在 SQL 层按 UTC 边界过滤。"""
    start_utc, _ = day_bounds_utc(start)
    _, end_utc = day_bounds_utc(end + timedelta(days=1))
    return list(
        session.exec(
            select(MealLog)
            .where(
                MealLog.user_id == user_id,
                col(MealLog.eaten_at) >= start_utc,
                col(MealLog.eaten_at) < end_utc,
            )
            .order_by(desc(col(MealLog.eaten_at)), desc(col(MealLog.id)))
        ).all()
    )


def meal_logs_for_day(session: Session, user_id: int, day: date) -> list[MealLog]:
    rows = meal_logs_for_range(session, user_id, day, day)
    return [row for row in rows if local_day(row.eaten_at) == day]


def _simple_groups(name: str) -> list[str]:
    text = name or ""
    out: list[str] = []
    if any(w in text for w in ("菜", "瓜", "茄", "笋", "菇", "萝卜", "番茄", "西红柿", "菠菜", "生菜", "海带", "木耳", "西兰花", "白菜", "胡萝卜")):
        out.append("vegetable")
    if any(w in text for w in ("苹果", "香蕉", "橙", "莓", "水果", "梨", "桃", "葡萄", "猕猴桃")):
        out.append("fruit")
    if any(w in text for w in ("牛奶", "酸奶", "奶", "芝士", "奶酪")):
        out.append("dairy")
    if any(w in text for w in ("燕麦", "全麦", "糙米", "玉米", "红薯", "地瓜")):
        out.append("whole_grain")
    if any(w in text for w in ("蛋", "鸡", "牛", "猪", "羊", "肉", "鱼", "虾", "豆腐", "豆浆", "豆干", "排骨")):
        out.append("protein")
    return out


def groups_for_log(log: MealLog) -> set[str]:
    groups = {str(item) for item in (log.food_groups or []) if item}
    if not groups:
        groups = set(_simple_groups(log.dish_name or ""))
    return groups


def compute_balance(logs: list[MealLog]) -> dict[str, Any]:
    """每日均衡度：五大类是否出现，0-100 分；没有记录时为 0 并说明原因。"""
    required = ["vegetable", "fruit", "dairy", "whole_grain", "protein"]
    present_set: set[str] = set()
    for log in logs:
        present_set |= groups_for_log(log)
    present = [g for g in required if g in present_set]
    gaps = [g for g in required if g not in present_set]
    if not logs:
        return {
            "score": 0,
            "present": [],
            "gaps": required,
            "gap_labels": [GROUP_LABELS.get(g, g) for g in required],
            "message": "今天还没有饮食记录，先记一餐再来看均衡度。",
            "note": "均衡度只看五大类是否出现，忽略份量与个人忌口，仅供参考。",
        }
    score = round(len(present) / len(required) * 100)
    gap_labels = [GROUP_LABELS.get(g, g) for g in gaps]
    if gaps:
        message = "今日还缺：" + "、".join(gap_labels) + "。下一餐可优先补上这些类别。"
    else:
        message = "五大类都出现了；接下来留意份量、少油少盐和个人忌口。"
    return {
        "score": int(score),
        "present": present,
        "gaps": gaps,
        "gap_labels": gap_labels,
        "message": message,
        "note": "均衡度只看蔬菜、水果、奶类、全谷物/薯类、优质蛋白五类是否出现，忽略份量与个人忌口，仅供参考。",
    }


def _collect_warnings(logs: list[MealLog]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for log in logs:
        for flag in (log.risk_flags or []):
            if not isinstance(flag, dict):
                continue
            key = (str(flag.get("code") or ""), str(flag.get("tag") or ""))
            if key in seen:
                continue
            seen.add(key)
            out.append({**flag, "meal_id": log.id, "dish_name": log.dish_name or ""})
    return out


def build_progress(
    session: Session,
    user: User,
    target_day: date,
    *,
    day_type: str | None = None,
) -> dict[str, Any]:
    """组合今日摄入 / 目标 / 运动消耗 / 慢病提醒 / 均衡度，供 API 与便签页复用。"""
    logs = meal_logs_for_day(session, user.id or 0, target_day)
    totals = day_totals(logs)
    base_targets: dict[str, Any] | None
    if day_type:
        try:
            base_targets = targets_for_day_type(user, day_type)
        except ValueError:
            base_targets = targets_for_user(user)
    else:
        base_targets = targets_for_user(user)
    burned = exercise_burn_for_day(session, user, target_day)
    protein_bonus = round(burned * EXERCISE_PROTEIN_BONUS_PER_100KCAL / 100.0, 1)
    warnings = _collect_warnings(logs) + extreme_diet_warnings(session, user, target_day)

    def bucket(consumed: float, target: float | None) -> dict[str, Any]:
        return {
            "consumed": round(consumed, 1),
            "target": None if target is None else (round(target, 1) if isinstance(target, float) and not float(target).is_integer() else int(target)),
            "remaining": None if target is None else round(target - consumed, 1),
        }

    cal_target = (base_targets["calorie_target_kcal"] + burned) if base_targets else None
    pro_target = (base_targets["protein_target_g"] + protein_bonus) if base_targets else None
    result: dict[str, Any] = {
        "date": target_day,
        "calories": bucket(totals["calories_kcal"], cal_target),
        "protein_g": bucket(totals["protein_g"], pro_target),
        "carbs_g": bucket(totals["carbs_g"], base_targets.get("carbs_target_g") if base_targets else None),
        "fat_g": bucket(totals["fat_g"], base_targets.get("fat_target_g") if base_targets else None),
        "fiber_g": bucket(totals["fiber_g"], base_targets.get("fiber_target_g") if base_targets else None),
        "meal_count": len(logs),
        "meals": logs,
        "balance": compute_balance(logs),
        "warnings": warnings,
        "burned_kcal": burned,
        "adjusted_calories": bucket(totals["calories_kcal"], cal_target) if burned else None,
        "adjusted_protein_g": bucket(totals["protein_g"], pro_target) if burned else None,
        "day_type": (base_targets or {}).get("day_type"),
        "day_type_label": (base_targets or {}).get("day_type_label"),
        "base_targets": base_targets,
        "totals": totals,
        "chronic_tags": list(user.chronic_tags or []),
        "limits": day_limits(user),
        "medical_disclaimer": MEDICAL_DISCLAIMER,
    }
    return result


def parse_month(month: str | None) -> tuple[date, date]:
    today = datetime.now().astimezone().date()
    if not month:
        year, mon = today.year, today.month
    else:
        try:
            parts = str(month).strip().split("-")
            if len(parts) not in (2, 3):
                raise ValueError
            year, mon = int(parts[0]), int(parts[1])
            if not 1 <= mon <= 12 or not 2000 <= year <= 2100:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise ValueError("month 格式应为 YYYY-MM") from exc
    last = calendar.monthrange(year, mon)[1]
    return date(year, mon, 1), date(year, mon, last)


def build_monthly_report(
    session: Session,
    user: User,
    month: str | None = None,
) -> dict[str, Any]:
    """自然月统计：热量与三大营养素日均、记录天数、达标天数与建议。"""
    start, end = parse_month(month)
    today = datetime.now().astimezone().date()
    upper = min(end, today)
    user_id = user.id or 0
    logs = meal_logs_for_range(session, user_id, start, min(end, today))
    logs = [
        row for row in logs
        if start <= local_day(row.eaten_at) <= end and local_day(row.eaten_at) <= today
    ]
    by_day: dict[date, list[MealLog]] = {}
    for row in logs:
        by_day.setdefault(local_day(row.eaten_at), []).append(row)
    totals = day_totals(logs)
    recorded_days = len(by_day)
    elapsed_days = max(1, (upper - start).days + 1) if upper >= start else 0
    targets = targets_for_user(user) or {}
    cal_target = targets.get("calorie_target_kcal")
    protein_target = targets.get("protein_target_g")
    avg = {
        key: (round(value / recorded_days, 1) if recorded_days else 0.0)
        for key, value in totals.items()
    }
    top_dish = Counter(row.dish_name or "未命名" for row in logs).most_common(1)[0][0] if logs else None
    days = []
    for day in sorted(by_day):
        day_logs = by_day[day]
        day_total = day_totals(day_logs)
        days.append({
            "date": day.isoformat(),
            "meal_count": len(day_logs),
            **{key: round(value, 1) for key, value in day_total.items()},
            "balance_score": compute_balance(day_logs)["score"],
        })
    data_sufficient = recorded_days >= 3
    suggestions: list[str] = []
    if not data_sufficient:
        suggestions.append(f"本月只记录了 {recorded_days} 天饮食（少于 3 天），数据不足，先坚持记录；日均值只代表已记录的日子。")
    else:
        if cal_target is not None:
            if avg["calories_kcal"] > cal_target * 1.1:
                suggestions.append(f"本月日均 {avg['calories_kcal']} kcal，高于目标 {cal_target} kcal 的 10% 以上。")
            elif avg["calories_kcal"] < cal_target * 0.9:
                suggestions.append(f"本月日均 {avg['calories_kcal']} kcal，低于目标 {cal_target} kcal 的 10% 以上。")
            else:
                suggestions.append(f"本月日均 {avg['calories_kcal']} kcal，接近目标 {cal_target} kcal。")
        if protein_target is not None and avg["protein_g"] < protein_target * 0.8:
            suggestions.append(f"本月日均蛋白质 {avg['protein_g']} g，低于目标 {protein_target} g。")
        suggestions.append("可结合每周风险复盘看高糖 / 高盐 / 高嘌呤的天数，再决定下个月先改哪一餐。")
    return {
        "month": f"{start.year:04d}-{start.month:02d}",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "days_in_month": (end - start).days + 1,
        "elapsed_days": elapsed_days,
        "recorded_days": recorded_days,
        "data_sufficient": data_sufficient,
        "meal_count": len(logs),
        "totals": {key: round(value, 1) for key, value in totals.items()},
        "daily_average": avg,
        "average_per_recorded_day": avg,
        "targets": {
            "calorie_target_kcal": cal_target,
            "protein_target_g": protein_target,
            "carbs_target_g": targets.get("carbs_target_g"),
            "fat_target_g": targets.get("fat_target_g"),
            "fiber_target_g": targets.get("fiber_target_g"),
        },
        "top_dish": top_dish,
        "days": days,
        "suggestions": suggestions,
        "suggestion": " ".join(suggestions),
        "risk_review_weekly": build_risk_review(session, user) if profile_direction(user) == "medical" else None,
        "disclaimer": "营养统计为估算，仅供参考，不构成医疗建议。",
    }
