"""健身餐单与采购清单（T-104）。

推荐顺序固定为：收藏且营养达标 → 同口味画像达标 → 其他达标健身菜。
数字来自现有 TDEE / 宏量目标和菜谱估算，不编造营养数值。
"""

from __future__ import annotations

import re
from typing import Any

from sqlmodel import Session, col, select

from app.models import PantryItem, Recipe, User
from app.services.favorite_profile import build_favorite_profile
from app.services.fitness import ACTIVITY_LABELS, GOAL_LABELS, targets_for_user
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import recommend_recipes
from app.services.recipe_helper import scale_recipe

MEAL_SLOTS: dict[str, dict[str, Any]] = {
    "breakfast": {"label": "早餐", "share": 0.25},
    "lunch": {"label": "午餐", "share": 0.35},
    "dinner": {"label": "晚餐", "share": 0.30},
    "snack": {"label": "加餐", "share": 0.10},
    "pre_workout": {"label": "练前餐", "share": 0.20},
    "post_workout": {"label": "练后餐", "share": 0.25},
    "regular": {"label": "日常正餐", "share": 0.30},
}
DAY_SLOTS = ("breakfast", "lunch", "dinner", "snack")
SLOT_LABELS = {
    "breakfast": "早餐",
    "lunch": "午餐",
    "dinner": "晚餐",
    "snack": "加餐",
    "pre_workout": "练前餐",
    "post_workout": "练后餐",
    "regular": "日常正餐",
}


class FitnessPlanError(ValueError):
    """健身餐单缺少必要档案或参数时给出可读原因。"""


def _slot_fit(recipe: Recipe, slot: str) -> float:
    title = recipe.title or ""
    scenes = set(recipe.meal_scenes or [])
    tags = set(recipe.tags or [])
    kcal = float(recipe.calories_kcal or 0)
    protein = float(recipe.protein_g or 0)
    carbs = float(recipe.carbs_g or 0)
    fat = float(recipe.fat_g or 0)
    if slot == "breakfast":
        if "早餐" in scenes or "早餐" in tags:
            return 1.0
        if kcal <= 350 and (recipe.time_minutes or 99) <= 20:
            return 0.45
        return 0.05
    if slot == "snack":
        if any(word in title for word in ("酸奶", "牛奶", "燕麦", "红薯", "水果", "香蕉")):
            return 1.0
        if "早餐" in scenes or "甜品" in tags:
            return 0.7
        if kcal <= 250:
            return 0.45
        return 0.05
    if slot == "pre_workout":
        if carbs >= 20 and fat <= 15:
            return 1.0
        if carbs >= 15 and kcal <= 450:
            return 0.6
        return 0.2
    if slot == "post_workout":
        if protein >= 20 and carbs >= 15:
            return 1.0
        if protein >= 15:
            return 0.7
        return 0.25
    return 1.0


def _nutrition_ok(recipe: Recipe, goal: str, goal_fit: float) -> bool:
    if goal == "maintain":
        return True
    if goal in {"lose_fat", "lose_weight"}:
        return goal_fit >= 0.6 and (recipe.calories_kcal or 0) <= 450 and (recipe.protein_g or 0) >= 10
    if goal == "gain_muscle":
        return goal_fit >= 0.6 and (recipe.protein_g or 0) >= 15
    if goal == "gain_weight":
        return goal_fit >= 0.6 or ((recipe.calories_kcal or 0) >= 350 and (recipe.protein_g or 0) >= 12)
    if goal == "body_recomp":
        return (goal_fit >= 0.8 or (recipe.protein_g or 0) >= 15) and (recipe.calories_kcal or 0) <= 550
    return goal_fit >= 0.6


def _tier(row: dict[str, Any], goal: str) -> int:
    recipe = row["recipe"]
    if not _nutrition_ok(recipe, goal, float(row.get("goal_fit") or 0)):
        return 9
    if row.get("is_favorite"):
        return 0
    if (row.get("profile_fit") or 0) >= 0.25:
        return 1
    return 2


def _tier_label(tier: int, goal_label: str) -> str:
    if tier == 0:
        return f"你收藏过的菜，符合当前{goal_label}营养要求"
    if tier == 1:
        return f"和你收藏的口味、主食材接近，符合{goal_label}营养要求"
    if tier == 2:
        return f"符合当前{goal_label}目标的通用健身菜"
    return "按这一餐的场景做的份量搭配，用于补足全天目标"


def _portion_for(recipe: Recipe, target_kcal: float) -> float:
    kcal = float(recipe.calories_kcal or 0)
    if kcal <= 0:
        return 1.0
    raw = target_kcal / kcal
    rounded = round(raw * 2) / 2
    return max(0.5, min(2.5, rounded))


def _macro_score(
    recipe: Recipe,
    target_kcal: float,
    target_protein: float,
    target_carbs: float,
    target_fat: float,
) -> float:
    portions = _portion_for(recipe, target_kcal)
    actual_kcal = float(recipe.calories_kcal or 0) * portions
    if actual_kcal <= 0:
        return 0.0
    gaps = [
        0.25 * abs(actual_kcal - target_kcal) / max(target_kcal, 1),
        0.30 * abs((recipe.protein_g or 0) * portions - target_protein) / max(target_protein, 1),
        0.25 * abs((recipe.carbs_g or 0) * portions - target_carbs) / max(target_carbs, 1),
        0.20 * abs((recipe.fat_g or 0) * portions - target_fat) / max(target_fat, 1),
    ]
    return max(0.0, 1.0 - sum(gaps))


def _meal_entry(row: dict[str, Any], slot: str, target_kcal: float, goal: str, goal_label: str) -> dict[str, Any]:
    recipe: Recipe = row["recipe"]
    tier = _tier(row, goal)
    portions = _portion_for(recipe, target_kcal)
    return {
        "slot": slot,
        "slot_label": MEAL_SLOTS.get(slot, {}).get("label", SLOT_LABELS.get(slot, slot)),
        "target_kcal": round(target_kcal),
        "tier": "favorite" if tier == 0 else "similar" if tier == 1 else "general",
        "tier_label": _tier_label(tier, goal_label),
        "reason": row.get("reason") or _tier_label(tier, goal_label),
        "recipe_id": recipe.id,
        "title": recipe.title,
        "description": recipe.description,
        "calories_per_serving_kcal": recipe.calories_kcal,
        "protein_per_serving_g": recipe.protein_g,
        "carbs_per_serving_g": recipe.carbs_g,
        "fat_per_serving_g": recipe.fat_g,
        "recipe_servings": portions,
        "calories_kcal": round((recipe.calories_kcal or 0) * portions),
        "protein_g": round((recipe.protein_g or 0) * portions, 1),
        "carbs_g": None if recipe.carbs_g is None else round(recipe.carbs_g * portions, 1),
        "fat_g": None if recipe.fat_g is None else round(recipe.fat_g * portions, 1),
        "time_minutes": recipe.time_minutes,
        "difficulty": recipe.difficulty,
        "tags": list(recipe.tags or []),
        "flavor_tags": list(recipe.flavor_tags or []),
        "cuisine": recipe.cuisine,
        "meal_scenes": list(recipe.meal_scenes or []),
        "is_favorite": bool(row.get("is_favorite")),
    }


def _advice(user: User, goal: str, targets: dict[str, Any]) -> list[str]:
    activity = ACTIVITY_LABELS.get(user.activity_level or "", "当前活动量")
    advice = [
        f"按档案里的活动量「{activity}」估算，先按餐单的参考份量吃；训练日也不要额外堆高热量的补剂或油炸食物。",
        "练前 1 到 2 小时吃易消化的主食和少量蛋白，别吃太油；练后 1 到 2 小时内安排一份高蛋白正餐，配主食和蔬菜。",
        f"全天蛋白质参考目标是 {targets['protein_target_g']} g，分散到 3 到 4 餐更轻松，不需要一餐全吃完。",
    ]
    if goal in {"lose_fat", "lose_weight"}:
        advice.append("减脂靠适度热量缺口，不用跳过某一餐或只吃蔬菜；如果连续不适、头晕或心慌，先停止并咨询专业人员。")
    elif goal in {"gain_muscle", "gain_weight"}:
        advice.append("增肌 / 增重不是靠一顿大吃；把主食、蛋白质和蔬菜分到每餐，训练后的那一餐别空腹硬扛。")
    else:
        advice.append("没有运动经验时从低强度开始，逐步增加；饮食和训练都不要突然加量。")
    if getattr(user, "fitness_scene", None) == "home":
        advice.append("居家训练后没有马上吃饭也没关系，在 1 到 2 小时内安排正餐即可。")
    elif getattr(user, "fitness_scene", None) == "gym":
        advice.append("去健身房前先吃点主食，别空腹做大重量训练；补水按口渴和出汗量调整。")
    if targets.get("adjusted_to_safety_floor"):
        advice.append("你的热量目标已按现有安全下限调整，不建议再自行压低热量，建议咨询注册营养师。")
    advice.append("以上为通用健身饮食参考，不构成医疗诊断或治疗方案；特殊疾病、孕期、术后或用药期间请遵医嘱。")
    return advice


def _collect_shopping(meals: list[dict[str, Any]], recipes_by_id: dict[int, Recipe], pantry_names: list[str]) -> dict[str, Any]:
    totals: dict[tuple[str, str], float] = {}
    approximate: dict[str, str] = {}
    sources: dict[str, list[str]] = {}
    for meal in meals:
        recipe = recipes_by_id[int(meal["recipe_id"])]
        scaled = scale_recipe(recipe, float(recipe.servings or 1) * float(meal["recipe_servings"]))
        for row in scaled["ingredients"]:
            name = row["name"]
            amount = row["scaled_amount"]
            sources.setdefault(name, [])
            if recipe.title not in sources[name]:
                sources[name].append(recipe.title)
            match = re.match(r"^(\d+(?:\.\d+)?)\s*(.*)$", amount)
            if row["scalable"] and match:
                unit = match.group(2).strip() or "份"
                key = (name, unit)
                totals[key] = totals.get(key, 0.0) + float(match.group(1))
            else:
                approximate[name] = amount
    have = {str(name).strip().lower() for name in pantry_names if str(name).strip()}
    items: list[dict[str, Any]] = []
    for (name, unit), quantity in totals.items():
        text = f"{round(quantity, 2):g}"
        items.append({
            "name": name,
            "amount": text,
            "unit": unit,
            "in_pantry": name.lower() in have,
            "source_recipes": sources.get(name, []),
        })
    for name, amount in approximate.items():
        if any(item["name"] == name for item in items):
            continue
        items.append({
            "name": name,
            "amount": amount,
            "unit": "",
            "in_pantry": name.lower() in have,
            "source_recipes": sources.get(name, []),
        })
    items.sort(key=lambda item: (item["in_pantry"], item["name"]))
    return {
        "items": items,
        "need_to_buy": [item["name"] for item in items if not item["in_pantry"]],
        "already_at_home": [item["name"] for item in items if item["in_pantry"]],
    }


def build_fitness_meal_plan(
    session: Session,
    user: User,
    *,
    scope: str = "day",
    meal_type: str | None = None,
) -> dict[str, Any]:
    """生成单日或单餐健身搭配，包含层级理由、份量营养和采购清单。"""
    if scope not in {"day", "meal"}:
        raise FitnessPlanError("scope 只能是 day 或 meal")
    targets = targets_for_user(user)
    if targets is None:
        raise FitnessPlanError("先完善健身档案里的性别、年龄、身高、体重和活动量，再生成餐单")
    context = build_nutrition_context(user)
    if context.daily_calorie_target is None:
        raise FitnessPlanError("当前档案还不能计算热量目标，请先完善身体档案")
    goal = user.goal or "maintain"
    goal_label = GOAL_LABELS.get(goal, goal)
    profile = build_favorite_profile(session, user.id or 0)
    # 只使用当前用户看得到的菜谱；推荐排序保留收藏画像 / 口味画像信息。
    recipes = list(
        session.exec(
            select(Recipe).where(
                col(Recipe.owner_id).is_(None) | (col(Recipe.owner_id) == user.id)
            )
        ).all()
    )
    rows = recommend_recipes(
        recipes,
        [],
        limit=max(1, len(recipes)),
        goal=goal,
        taste_prefs=list(user.taste_prefs or []),
        exclude_allergens=list(user.allergens or []),
        exclude_ingredient_terms=list(context.avoid_terms),
        favorite_recipe_ids=profile["favorite_ids"],
        favorite_profile=profile,
        diversify=False,
    )
    by_id = {int(row["recipe"].id): row for row in rows if row["recipe"].id is not None}
    recipes_by_id = {int(recipe.id): recipe for recipe in recipes if recipe.id is not None}

    if scope == "meal":
        if meal_type not in MEAL_SLOTS:
            raise FitnessPlanError("单餐的 meal_type 可选：早餐、午餐、晚餐、加餐、练前餐、练后餐、日常正餐")
        slots = [meal_type]
    else:
        slots = list(DAY_SLOTS)

    selected: list[dict[str, Any]] = []
    used: set[int] = set()
    for slot in slots:
        share = float(MEAL_SLOTS[slot]["share"])
        target_kcal = float(context.daily_calorie_target) * share
        target_protein = float(context.protein_target_g or 0) * share
        target_carbs = float(context.carbs_target_g or 0) * share
        target_fat = float(context.fat_target_g or 0) * share
        candidates = []
        for recipe_id, row in by_id.items():
            if recipe_id in used:
                continue
            fit = _slot_fit(row["recipe"], slot)
            if fit <= 0.05:
                continue
            candidates.append((row, fit))
        if not candidates:
            # 仍保留可生成的菜，不拿其他餐次的菜硬替换成不符合目标的菜。
            continue
        candidates.sort(
            key=lambda pair: (
                _tier(pair[0], goal),
                -_slot_fit(pair[0]["recipe"], slot),
                -_macro_score(pair[0]["recipe"], target_kcal, target_protein, target_carbs, target_fat),
                -float(pair[0].get("goal_fit") or 0),
                -float(pair[0].get("profile_fit") or 0),
                -float(pair[0]["recipe"].tasty_score or 0),
                pair[0]["recipe"].id or 0,
            )
        )
        row, _fit = candidates[0]
        recipe = row["recipe"]
        selected.append(_meal_entry(row, slot, target_kcal, goal, goal_label))
        used.add(int(recipe.id))

    if not selected:
        raise FitnessPlanError("暂时没有符合当前目标和饮食限制的菜，请放宽条件或补充菜谱")

    total = {
        "calories_kcal": sum(int(item["calories_kcal"]) for item in selected),
        "protein_g": round(sum(float(item["protein_g"]) for item in selected), 1),
        "carbs_g": round(sum(float(item["carbs_g"] or 0) for item in selected), 1),
        "fat_g": round(sum(float(item["fat_g"] or 0) for item in selected), 1),
    }
    pantry_names = list(
        session.exec(select(PantryItem.name).where(PantryItem.user_id == user.id)).all()
    ) if user.id is not None else []
    shopping = _collect_shopping(selected, recipes_by_id, pantry_names)
    return {
        "scope": scope,
        "meal_type": meal_type,
        "goal": goal,
        "goal_label": goal_label,
        "targets": {
            "daily_calories_kcal": context.daily_calorie_target,
            "protein_g": context.protein_target_g,
            "fat_g": context.fat_target_g,
            "carbs_g": context.carbs_target_g,
            "meal_kcal_min": context.meal_kcal_min,
            "meal_kcal_max": context.meal_kcal_max,
        },
        "meals": selected,
        "totals": total,
        "shopping_list": shopping,
        "activity_level": user.activity_level,
        "fitness_scene": getattr(user, "fitness_scene", None),
        "advice": _advice(user, goal, targets),
        "disclaimer": "营养数字为估算，仅供参考；不构成医疗诊断、治疗方案或专业处方。",
    }


def save_shopping_items(session: Session, user: User, plan: dict[str, Any]) -> list[dict[str, Any]]:
    """把餐单采购清单中还没有写进购物清单的项保存，跳过已在冰箱里的食材。"""
    from app.models import ShoppingItem

    existing = {
        (item.name.strip().lower(), item.unit or "")
        for item in session.exec(select(ShoppingItem).where(ShoppingItem.user_id == user.id)).all()
    }
    added: list[ShoppingItem] = []
    for item in plan["shopping_list"]["items"]:
        if item["in_pantry"]:
            continue
        name = str(item["name"]).strip()
        unit = str(item.get("unit") or "")
        key = (name.lower(), unit)
        if not name or key in existing:
            continue
        record = ShoppingItem(
            user_id=user.id or 0,
            name=name,
            quantity=str(item.get("amount") or ""),
            unit=unit or None,
        )
        session.add(record)
        added.append(record)
        existing.add(key)
    session.commit()
    for record in added:
        session.refresh(record)
    return [
        {"id": record.id, "name": record.name, "quantity": record.quantity, "unit": record.unit, "done": record.done}
        for record in added
    ]


def list_shopping_items(session: Session, user: User) -> list[dict[str, Any]]:
    from app.models import ShoppingItem

    rows = session.exec(
        select(ShoppingItem)
        .where(ShoppingItem.user_id == user.id)
        .order_by(ShoppingItem.id)  # type: ignore[arg-type]
    ).all()
    return [
        {"id": row.id, "name": row.name, "quantity": row.quantity, "unit": row.unit, "done": row.done}
        for row in rows
    ]
