"""健身档案的营养目标计算（T-37，FR-18）：Mifflin-St Jeor + 活动系数 + 模式调整。"""

from __future__ import annotations

from typing import Any

from app.models import User

ACTIVITY_FACTORS = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "active": 1.725,
    "very_active": 1.9,
}
ACTIVITY_LABELS = {
    "sedentary": "久坐",
    "light": "轻度活动",
    "moderate": "中度活动",
    "active": "活跃",
    "very_active": "非常活跃",
}
GOAL_LABELS = {
    "gain_weight": "增重",
    "gain_muscle": "增肌",
    "lose_weight": "减肥",
    "lose_fat": "减脂",
    "body_recomp": "塑形",
    "maintain": "保持",
}
GOAL_ADJUST = {
    "gain_muscle": 250,
    "gain_weight": 400,
    "lose_weight": -400,
    "lose_fat": -400,
    "body_recomp": 0,
    "maintain": 0,
}
SAFETY_FLOOR = {"male": 1500, "female": 1200}
PROTEIN_G_PER_KG = {
    "gain_weight": 1.8,
    "gain_muscle": 1.8,
    "lose_weight": 1.8,
    "lose_fat": 1.8,
    "body_recomp": 1.8,
    "maintain": 1.2,
}

DISCLAIMER = "按 Mifflin-St Jeor 估算，仅供参考，不构成医疗建议。"


def calculate_bmr(sex: str, age: int, height_cm: float, weight_kg: float) -> float:
    """Mifflin-St Jeor BMR（kcal/天）。"""
    if sex not in {"male", "female"}:
        raise ValueError(f"未知性别：{sex}")
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + (5 if sex == "male" else -161)


def calculate_tdee(bmr: float, activity_level: str) -> float:
    if activity_level not in ACTIVITY_FACTORS:
        raise ValueError(f"未知活动水平：{activity_level}")
    return bmr * ACTIVITY_FACTORS[activity_level]


def calculate_targets(
    sex: str,
    age: int,
    height_cm: float,
    weight_kg: float,
    activity_level: str,
    goal: str | None = None,
) -> dict[str, Any]:
    """返回 BMR / TDEE / 热量目标 / 蛋白质目标 + 来路与提示。"""
    mode = goal or "maintain"
    if mode not in GOAL_LABELS:
        raise ValueError(f"未知目标：{mode}")
    bmr = calculate_bmr(sex, age, height_cm, weight_kg)
    tdee = calculate_tdee(bmr, activity_level)
    adjust = GOAL_ADJUST[mode]
    raw_target = round(tdee + adjust)
    floor = SAFETY_FLOOR[sex]
    adjusted = raw_target < floor
    target = max(raw_target, floor)
    protein = round(weight_kg * PROTEIN_G_PER_KG[mode])
    notes = [DISCLAIMER]
    if adjusted:
        notes.append("已按安全下限调整，建议咨询专业人士。")
    if age < 18:
        notes.append("未成年人请在监护人和专业人士指导下参考，不把本结果当作饮食方案。")
    return {
        "bmr": round(bmr, 2),
        "tdee": round(tdee, 2),
        "calorie_target_kcal": int(target),
        "protein_target_g": int(protein),
        "mode": mode,
        "mode_label": GOAL_LABELS[mode],
        "mode_adjust_kcal": adjust,
        "adjusted_to_safety_floor": adjusted,
        "notes": notes,
    }


def targets_for_user(user: User) -> dict[str, Any] | None:
    """档案不完整时返回 None（提示先完善档案）。"""
    required = ("sex", "age", "height_cm", "weight_kg", "activity_level")
    if any(getattr(user, field, None) is None for field in required):
        return None
    try:
        return calculate_targets(
            user.sex,
            int(user.age),
            float(user.height_cm),
            float(user.weight_kg),
            user.activity_level,
            user.goal or "maintain",
        )
    except (ValueError, TypeError):
        return None


def profile_dict(user: User) -> dict[str, Any] | None:
    """把 User 的健身档案字段转成可 JSON 序列化的 dict。"""
    if targets_for_user(user) is None:
        return None
    return {
        "sex": user.sex,
        "age": user.age,
        "height_cm": user.height_cm,
        "weight_kg": user.weight_kg,
        "activity_level": user.activity_level,
        "goal": user.goal or "maintain",
        "target_weight_kg": user.target_weight_kg,
        "taste_prefs": user.taste_prefs or [],
        "allergens": user.allergens or [],
    }
