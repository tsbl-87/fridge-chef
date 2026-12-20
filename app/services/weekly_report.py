"""T-145 周报：最近 7 天（含结束日）的饮食、体重、口味与建议。"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlmodel import Session, select

from app.models import MealLog, Recipe, User, WeightLog
from app.services.fitness import targets_for_user

MIN_RECORD_DAYS = 3


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return value.astimezone(UTC)


def _local_date(value: datetime) -> date:
    return _as_utc(value).astimezone().date()


def _dish_name(session: Session, log: MealLog) -> str:
    if log.dish_name:
        return log.dish_name
    if log.recipe_id is not None:
        recipe = session.get(Recipe, log.recipe_id)
        if recipe is not None:
            return recipe.title
    return "未命名"


def build_weekly_report(
    session: Session, user: User, end_day: date | None = None
) -> dict[str, Any]:
    """最近 7 天（含 end_day）的周报。少于 3 天有记录时 data_sufficient=False。"""
    user_id = user.id or 0
    end = end_day or datetime.now().astimezone().date()
    start = end - timedelta(days=6)

    from app.services.diet_stats import meal_logs_for_range

    meal_logs = meal_logs_for_range(session, user_id, start, end)
    # 统计按时间正序处理，top_dish 并列时保持“更早出现的菜”与旧行为一致。
    meal_logs = sorted(meal_logs, key=lambda log: (log.eaten_at, log.id or 0))
    by_day: dict[date, list[MealLog]] = {}
    for log in meal_logs:
        by_day.setdefault(_local_date(log.eaten_at), []).append(log)

    daily: list[dict[str, Any]] = []
    for offset in range(7):
        day = start + timedelta(days=offset)
        logs = by_day.get(day, [])
        from app.services.diet_stats import compute_balance

        daily.append(
            {
                "date": day.isoformat(),
                "calories_kcal": round(sum(log.calories_kcal for log in logs), 1),
                "protein_g": round(sum(log.protein_g for log in logs), 1),
                "carbs_g": round(sum(float(log.carbs_g or 0) for log in logs), 1),
                "fat_g": round(sum(float(log.fat_g or 0) for log in logs), 1),
                "fiber_g": round(sum(float(log.fiber_g or 0) for log in logs), 1),
                "added_sugar_g": round(sum(float(log.added_sugar_g or 0) for log in logs), 1),
                "sodium_mg": round(sum(float(log.sodium_mg or 0) for log in logs), 1),
                "balance_score": compute_balance(logs)["score"] if logs else None,
                "meal_count": len(logs),
            }
        )
    recorded_days = sum(1 for row in daily if row["meal_count"] > 0)
    total_calories = sum(row["calories_kcal"] for row in daily)
    total_protein = sum(row["protein_g"] for row in daily)
    total_carbs = sum(row["carbs_g"] for row in daily)
    total_fat = sum(row["fat_g"] for row in daily)
    total_fiber = sum(row["fiber_g"] for row in daily)

    weight_rows = [
        row
        for row in session.exec(
            select(WeightLog).where(WeightLog.user_id == user_id)
        ).all()
        if start <= _local_date(row.recorded_at) <= end
    ]
    weight_rows.sort(key=lambda row: (row.recorded_at, row.id or 0))
    weights = [round(float(row.weight_kg), 1) for row in weight_rows]
    weight_change = round(weights[-1] - weights[0], 1) if len(weights) >= 2 else None

    dish_counter: Counter[str] = Counter()
    for log in meal_logs:
        dish_counter[_dish_name(session, log)] += 1
    top_dish = dish_counter.most_common(1)[0][0] if dish_counter else None

    targets = targets_for_user(user) or {}
    calorie_target = targets.get("calorie_target_kcal")
    protein_target = targets.get("protein_target_g")
    avg_calories = round(total_calories / recorded_days, 1) if recorded_days else 0.0
    avg_protein = round(total_protein / recorded_days, 1) if recorded_days else 0.0
    avg_carbs = round(total_carbs / recorded_days, 1) if recorded_days else 0.0
    avg_fat = round(total_fat / recorded_days, 1) if recorded_days else 0.0
    avg_fiber = round(total_fiber / recorded_days, 1) if recorded_days else 0.0

    data_sufficient = recorded_days >= MIN_RECORD_DAYS
    suggestions: list[str] = []
    if not data_sufficient:
        suggestions.append(
            f"本周只记录了 {recorded_days} 天饮食（少于 {MIN_RECORD_DAYS} 天），数据不足，建议先坚持记录。"
        )
    else:
        if calorie_target is not None:
            if avg_calories > calorie_target * 1.1:
                suggestions.append(
                    f"日均 {avg_calories} kcal，高于目标 {calorie_target} kcal 约 10% 以上，可留意份量。"
                )
            elif avg_calories < calorie_target * 0.9:
                suggestions.append(
                    f"日均 {avg_calories} kcal，低于目标 {calorie_target} kcal 约 10% 以上，注意别吃太少。"
                )
            else:
                suggestions.append(f"日均 {avg_calories} kcal，接近目标 {calorie_target} kcal。")
        else:
            suggestions.append(f"日均摄入 {avg_calories} kcal。")
        if protein_target is not None and avg_protein < protein_target * 0.8:
            suggestions.append(
                f"日均蛋白质 {avg_protein} g，低于目标 {protein_target} g，可以考虑加点蛋奶或瘦肉。"
            )
        if weight_change is not None and abs(weight_change) >= 0.2:
            direction = "下降" if weight_change < 0 else "上升"
            suggestions.append(f"本周体重{direction} {abs(weight_change)} kg。")

    from app.services.medical_rules import build_risk_review, extreme_diet_warnings

    scored_days = [row["balance_score"] for row in daily if row["balance_score"] is not None]
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "days": 7,
        "recorded_days": recorded_days,
        "data_sufficient": data_sufficient,
        "meals": {
            "count": len(meal_logs),
            "avg_calories_kcal": avg_calories,
            "avg_protein_g": avg_protein,
            "avg_carbs_g": avg_carbs,
            "avg_fat_g": avg_fat,
            "avg_fiber_g": avg_fiber,
            "total_carbs_g": round(total_carbs, 1),
            "total_fat_g": round(total_fat, 1),
            "total_fiber_g": round(total_fiber, 1),
            "daily": daily,
        },
        "weight": {
            "records": len(weight_rows),
            "start_kg": weights[0] if weights else None,
            "end_kg": weights[-1] if weights else None,
            "change_kg": weight_change,
            "series": [
                {
                    "date": _local_date(row.recorded_at).isoformat(),
                    "weight_kg": round(float(row.weight_kg), 1),
                }
                for row in weight_rows
            ],
        },
        "top_dish": top_dish,
        "targets": {
            "calorie_target_kcal": calorie_target,
            "protein_target_g": protein_target,
            "carbs_target_g": targets.get("carbs_target_g"),
            "fat_target_g": targets.get("fat_target_g"),
            "fiber_target_g": targets.get("fiber_target_g"),
        },
        "balance_average": round(sum(scored_days) / len(scored_days), 1) if scored_days else None,
        "risk_review": build_risk_review(session, user, end_day=end),
        "health_warnings": extreme_diet_warnings(session, user, end),
        "suggestions": suggestions,
        "suggestion": " ".join(suggestions),
    }
