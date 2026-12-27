"""健身档案的营养目标计算（T-37，FR-18）：Mifflin-St Jeor + 活动系数 + 模式调整。"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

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

FITNESS_GOAL_OPTIONS = (
    "gain_muscle",
    "gain_weight",
    "lose_fat",
    "lose_weight",
    "body_recomp",
)
FITNESS_GOAL_LABELS = {code: GOAL_LABELS[code] for code in FITNESS_GOAL_OPTIONS}
PROFILE_DIRECTIONS = ("fitness", "healthy", "medical")
PROFILE_DIRECTION_LABELS = {
    "fitness": "健身",
    "healthy": "普通",
    "medical": "医疗健康",
}

DISCLAIMER = "按 Mifflin-St Jeor 估算，仅供参考，不构成医疗建议。"

# 首次用到健身档案时补建的参考画像：不是用户真实身体数据，前端会显著提示按实际修改。
# 用户指定的人群区间是「21–22 岁男性、身高 175–185 cm、体重 120–140 kg」，
# 热量/蛋白质公式需要单值，故取区间中值（22 岁 / 180 cm / 130 kg）落库，
# 对外说明始终带上 DEFAULT_PROFILE_RANGE，避免把中值误说成用户真实数据。
DEFAULT_PROFILE: dict[str, Any] = {
    "sex": "male",
    "age": 22,
    "height_cm": 180.0,
    "weight_kg": 130.0,
    "activity_level": "moderate",
    "goal": "maintain",
}
DEFAULT_PROFILE_RANGE = "21–22 岁男性、身高 175–185 cm、体重 120–140 kg"

DAY_TYPE_LABELS = {"training": "训练日", "rest": "休息日", "normal": "普通日"}
TRAINING_DAY_CALORIE_BONUS = 150
TRAINING_DAY_FAT_RATIO = 0.22
DAY_FAT_RATIO = 0.25
FIBER_TARGET_G = 25


def _with_macros(targets: dict[str, Any], *, fat_ratio: float = DAY_FAT_RATIO) -> dict[str, Any]:
    """在热量 / 蛋白质目标上补出脂肪、碳水与纤维参考值。"""
    kcal = int(targets["calorie_target_kcal"])
    protein = int(targets["protein_target_g"])
    fat = max(0, round(kcal * fat_ratio / 9))
    carbs = max(0, round((kcal - protein * 4 - fat * 9) / 4))
    return {
        **targets,
        "carbs_target_g": int(carbs),
        "fat_target_g": int(fat),
        "fiber_target_g": FIBER_TARGET_G,
    }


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
    *,
    adaptive_tdee: float | None = None,
    tdee_confidence: str = "low",
) -> dict[str, Any]:
    """返回 BMR / TDEE / 热量目标 / 蛋白质目标 + 来路与提示。

    adaptive_tdee 存在时（T-146 自适应 TDEE）优先用它，并夹在公式 TDEE 的 ±20% 内。
    """
    mode = goal or "maintain"
    if mode not in GOAL_LABELS:
        raise ValueError(f"未知目标：{mode}")
    bmr = calculate_bmr(sex, age, height_cm, weight_kg)
    formula_tdee = calculate_tdee(bmr, activity_level)
    tdee = formula_tdee
    tdee_source = "formula"
    notes = [DISCLAIMER]
    if adaptive_tdee is not None:
        low, high = formula_tdee * 0.8, formula_tdee * 1.2
        clamped = min(max(float(adaptive_tdee), low), high)
        if abs(clamped - float(adaptive_tdee)) > 0.05 or abs(clamped - low) <= 0.05 or abs(clamped - high) <= 0.05:
            notes.append("数据波动大，已按 ±20% 收敛。")
        tdee = clamped
        tdee_source = "adaptive"
    adjust = GOAL_ADJUST[mode]
    raw_target = round(tdee + adjust)
    floor = SAFETY_FLOOR[sex]
    adjusted = raw_target < floor
    target = max(raw_target, floor)
    protein = round(weight_kg * PROTEIN_G_PER_KG[mode])
    if adjusted:
        notes.append("已按安全下限调整，建议咨询专业人士。")
    if age < 18:
        notes.append("未成年人请在监护人和专业人士指导下参考，不把本结果当作饮食方案。")
    return _with_macros({
        "bmr": round(bmr, 2),
        "tdee": round(tdee, 2),
        "formula_tdee": round(formula_tdee, 2),
        "tdee_source": tdee_source,
        "confidence": tdee_confidence if tdee_source == "adaptive" else "low",
        "calorie_target_kcal": int(target),
        "protein_target_g": int(protein),
        "mode": mode,
        "mode_label": GOAL_LABELS[mode],
        "mode_adjust_kcal": adjust,
        "adjusted_to_safety_floor": adjusted,
        "notes": notes,
    })


def targets_for_user(user: User) -> dict[str, Any] | None:
    """档案不完整时返回 None（提示先完善档案）。"""
    if (
        user.sex is None
        or user.age is None
        or user.height_cm is None
        or user.weight_kg is None
        or user.activity_level is None
    ):
        return None
    try:
        return calculate_targets(
            user.sex,
            int(user.age),
            float(user.height_cm),
            float(user.weight_kg),
            user.activity_level,
            user.goal or "maintain",
            adaptive_tdee=user.adaptive_tdee_kcal,
            tdee_confidence=getattr(user, "tdee_confidence", None) or "low",
        )
    except (ValueError, TypeError):
        return None


def is_default_profile(user: User) -> bool:
    """五项仍是通用参考值 = 档案尚未按用户实际数据改过。"""
    return all(getattr(user, key, None) == value for key, value in DEFAULT_PROFILE.items())


def ensure_profile(session: Session, user: User) -> bool:
    """首次用到档案时补建一份通用参考档案；已有完整档案时不做任何写操作。

    只填补空缺字段，保留用户已经填过的部分，不覆盖真实数据。返回本次是否新建成功。
    """
    if targets_for_user(user) is not None:
        return False
    for key, value in DEFAULT_PROFILE.items():
        if getattr(user, key, None) is None:
            setattr(user, key, value)
    targets = targets_for_user(user)
    if targets is None:
        return False
    # 进度页/推荐等也读这两个目标字段，补建时一并同步。
    user.daily_calorie_target = targets["calorie_target_kcal"]
    user.protein_target_g = targets["protein_target_g"]
    session.add(user)
    session.commit()
    session.refresh(user)
    return True


def targets_for_day_type(user: User, day_type: str | None = None) -> dict[str, Any] | None:
    """健身方向的两套摄入标准：训练日 vs 休息日（非健身按普通日）。

    训练日估算在目标热量上 +150 kcal，并把脂肪供能比从 25% 降到 22%
    （碳水相应增加、蛋白质不变），用于训练后的加餐安排；这是估算口径，
    不是医学处方。
    """
    base = targets_for_user(user)
    if base is None:
        return None
    kind = (day_type or "rest").strip().lower()
    if kind not in {"training", "rest", "normal"}:
        raise ValueError("day_type 只能是 training、rest 或 normal")
    if profile_direction(user) != "fitness":
        kind = "normal"
    if kind == "training":
        bonus = TRAINING_DAY_CALORIE_BONUS
        adjusted = base["calorie_target_kcal"] + bonus
        with_bonus = {
            **base,
            "calorie_target_kcal": int(adjusted),
            "notes": [*base["notes"], f"训练日：目标热量 +{bonus} kcal，脂肪供能比约 22%，碳水相应增加（估算）。"],
        }
        result = _with_macros(with_bonus, fat_ratio=TRAINING_DAY_FAT_RATIO)
        result["day_type"] = "training"
        result["day_type_label"] = DAY_TYPE_LABELS["training"]
        return result
    result = dict(base)
    result["day_type"] = kind
    result["day_type_label"] = DAY_TYPE_LABELS[kind]
    return result


def selected_fitness_goals(user: User) -> list[str]:
    """只返回合法的健身子目标（旧档案可能还没有这个字段）。"""
    return [g for g in (user.fitness_goals or []) if g in FITNESS_GOAL_OPTIONS]


def profile_direction(user: User) -> str:
    """切换即可进入所选方向；健身模式允许先不选子目标，由后续对话再补。"""
    stored = getattr(user, "profile_direction", None)
    if stored == "medical":
        return "medical"
    if stored == "fitness":
        return "fitness"
    if selected_fitness_goals(user):
        return "fitness"
    return "healthy"


def normalize_goal_choice(
    fitness_goals: list[str] | None,
    primary_goal: str | None = None,
) -> tuple[list[str], str]:
    """把「方向 + 多选目标 + 主目标」归一成落库值；健康饮食没有子目标，用 maintain。"""
    goals = list(dict.fromkeys(fitness_goals or []))
    for goal in goals:
        if goal not in FITNESS_GOAL_OPTIONS:
            raise ValueError("健身目标只能从增肌、增重、减脂、减肥、塑形里选")
    if not goals:
        if primary_goal and primary_goal != "maintain":
            raise ValueError("健康饮食模式不需要健身主目标")
        return [], "maintain"
    if primary_goal is None:
        primary_goal = goals[0]
    if primary_goal not in goals:
        raise ValueError("主目标必须是已勾选的健身目标之一")
    return goals, primary_goal


def apply_goal_choice(
    user: User,
    fitness_goals: list[str] | None,
    primary_goal: str | None = None,
) -> dict[str, Any] | None:
    """写入方向选择并重算营养目标；档案不完整时返回 None。"""
    goals, primary = normalize_goal_choice(fitness_goals, primary_goal)
    return apply_profile_direction(
        user,
        "fitness" if goals else "healthy",
        fitness_goals=goals,
        primary_goal=primary,
    )


def apply_profile_direction(
    user: User,
    direction: str,
    fitness_goals: list[str] | None = None,
    primary_goal: str | None = None,
) -> dict[str, Any] | None:
    """切换三个顶层方向之一，并重算营养目标。"""
    if direction not in PROFILE_DIRECTIONS:
        raise ValueError("方向只能选健身、健康饮食或医疗健康")
    if direction == "medical":
        if fitness_goals:
            raise ValueError("医疗健康模式不设健身目标")
        if primary_goal not in (None, "maintain"):
            raise ValueError("医疗健康模式的主目标只能是 maintain")
        user.fitness_goals = []
        user.goal = "maintain"
    elif direction == "healthy":
        user.fitness_goals = []
        user.goal = "maintain"
    else:
        goals, primary = normalize_goal_choice(fitness_goals, primary_goal)
        user.fitness_goals = goals
        user.goal = primary
    user.profile_direction = direction
    targets = targets_for_user(user)
    if targets is not None:
        user.daily_calorie_target = targets["calorie_target_kcal"]
        user.protein_target_g = targets["protein_target_g"]
    return targets


def profile_dict(user: User) -> dict[str, Any] | None:
    """把 User 的健身档案字段转成可 JSON 序列化的 dict。"""
    if targets_for_user(user) is None:
        return None
    fitness_goals = selected_fitness_goals(user)
    return {
        "sex": user.sex,
        "age": user.age,
        "height_cm": user.height_cm,
        "weight_kg": user.weight_kg,
        "activity_level": user.activity_level,
        "goal": user.goal or "maintain",
        "direction": profile_direction(user),
        "fitness_goals": fitness_goals,
        "target_weight_kg": user.target_weight_kg,
        "fitness_scene": user.fitness_scene if user.fitness_scene in ("home", "gym") else None,
        "taste_prefs": user.taste_prefs or [],
        "allergens": user.allergens or [],
        "dietary_restrictions": user.dietary_restrictions or [],
        "medical_notes": user.medical_notes or None,
        "chronic_tags": list(getattr(user, "chronic_tags", None) or []),
        "training_days_per_week": getattr(user, "training_days_per_week", None),
    }
