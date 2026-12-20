"""菜品替换：把菜谱里的一个食材换成营养量级相近的同类食材并重算每份营养（估算）。"""

from __future__ import annotations

import copy
from typing import Any

from sqlmodel import Session

from app.models import FoodNutrition, Recipe, User
from app.services.food_nutrition import catalog_rows, find_food, food_to_dict
from app.services.recipe_helper import _APPROXIMATE_AMOUNTS, _parse_amount

_COUNT_UNITS = {"个", "只", "颗", "根", "片", "块", "把", "瓣", "朵", "条", "枚", "段"}
_UNIT_GRAMS = {
    "克": 1.0, "g": 1.0, "千克": 1000.0, "kg": 1000.0,
    "根": 80.0, "片": 20.0, "块": 30.0, "把": 100.0, "瓣": 5.0, "朵": 15.0, "条": 100.0,
    "勺": 10.0, "小勺": 5.0, "汤匙": 15.0, "茶匙": 5.0, "碗": 200.0, "杯": 250.0,
}


class RecipeReplaceError(ValueError):
    """替换失败时给用户看的说明。"""


def _find_ingredient_index(recipe: Recipe, ingredient: str) -> int | None:
    target = (ingredient or "").strip().lower()
    if not target:
        return None
    rows = recipe.ingredients or []
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip().lower()
        if name == target:
            return index
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip().lower()
        if target in name or name in target:
            return index
    return None


def _grams_for(row: dict[str, Any], food: FoodNutrition) -> float:
    raw = str(row.get("amount") or "").strip()
    if raw in _APPROXIMATE_AMOUNTS or not raw:
        return float(food.serving_grams or 100)
    quantity, suffix = _parse_amount(raw)
    if quantity is None:
        return float(food.serving_grams or 100)
    unit = str(row.get("unit") or suffix or "").strip()
    if unit in {"克", "g", "G"}:
        return max(1.0, quantity)
    if unit.lower() in {"kg", "千克"}:
        return max(1.0, quantity * 1000)
    if unit in _UNIT_GRAMS:
        return max(1.0, quantity * _UNIT_GRAMS[unit])
    if unit in _COUNT_UNITS or not unit:
        return max(1.0, quantity * float(food.serving_grams or 100))
    return max(1.0, quantity * float(food.serving_grams or 100))


def _food_label(food: FoodNutrition) -> str:
    return " ".join([food.food_name, *(food.aliases or [])]).lower()


def _all_avoid_terms(exclude_terms: list[str] | None, user: User | None) -> list[str]:
    terms = [str(x).strip() for x in (exclude_terms or []) if str(x).strip()]
    if user is not None:
        from app.services.nutrition_context import build_nutrition_context

        for term in build_nutrition_context(user).avoid_terms:
            if term not in terms:
                terms.append(str(term))
    return terms


def _blocked_for_chronic(user: User | None, food: FoodNutrition) -> bool:
    """食材级慢病硬过滤：与慢病标签明显冲突的替代食材不进候选，也不允许显式指定。"""
    if user is None:
        return False
    tags = set(user.chronic_tags or [])
    if "type2_diabetes" in tags and (float(food.added_sugar_g or 0) >= 15 or int(food.gi_value or 0) >= 70):
        return True
    if "hypertension" in tags and float(food.sodium_mg or 0) >= 600:
        return True
    if "gout" in tags and (food.purine_level == "high" or float(food.purine_mg or 0) >= 200):
        return True
    if "hyperlipidemia" in tags and float(food.fat_g or 0) >= 20:
        return True
    return False


def suggest_replacements(
    session: Session,
    ingredient: str,
    *,
    limit: int = 5,
    exclude_terms: list[str] | None = None,
    user: User | None = None,
) -> dict[str, Any]:
    """按同一食物大类与热量接近度给出候选；找不到时返回空列表和原因。"""
    target = find_food(session, ingredient)
    if target is None:
        return {"found_target": False, "candidates": [], "message": f"本地营养库没有找到「{ingredient}」的营养数据。"}
    foods = catalog_rows(session)
    excludes = [x.lower() for x in _all_avoid_terms(exclude_terms, user)]
    candidates: list[FoodNutrition] = []
    for food in foods:
        if food.food_name == target.food_name or food.food_group != target.food_group:
            continue
        label = " ".join([food.food_name, *(food.aliases or [])]).lower()
        if any(term in label for term in excludes):
            continue
        if _blocked_for_chronic(user, food):
            continue
        base_kcal = float(target.calories_kcal or 0)
        diff_kcal = float(food.calories_kcal or 0) - base_kcal
        tolerance = max(15.0, base_kcal * 0.35)
        if abs(diff_kcal) > tolerance:
            continue
        candidates.append(food)
    candidates.sort(key=lambda f: (abs(float(f.calories_kcal or 0) - float(target.calories_kcal or 0)), f.food_name))
    limited = candidates[: max(1, min(int(limit), 10))]
    return {
        "found_target": True,
        "ingredient": target.food_name,
        "target_per_100g": food_to_dict(target)["per_100g"],
        "candidates": [
            {
                "food_name": f.food_name,
                "food_group": f.food_group,
                "calories_kcal": f.calories_kcal,
                "protein_g": f.protein_g,
                "carbs_g": f.carbs_g,
                "fat_g": f.fat_g,
                "calories_difference_per_100g": round(float(f.calories_kcal or 0) - float(target.calories_kcal or 0), 1),
            }
            for f in limited
        ],
        "message": "" if limited else "没有找到同类的合适替代；可以明确指定一个替代食材，或手动调整。",
    }


def _apply_replacement(recipe: Recipe, row: dict[str, Any], target: FoodNutrition, rep: FoodNutrition) -> tuple[list[dict[str, Any]], dict[str, Any], float]:
    old_grams = _grams_for(row, target)
    old_kcal = float(target.calories_kcal or 0) * old_grams / 100.0
    rep_kcal_per_g = float(rep.calories_kcal or 0) / 100.0
    new_grams = old_grams if rep_kcal_per_g <= 0 else old_kcal / rep_kcal_per_g
    new_grams = max(5.0, min(2000.0, new_grams))
    new_rows = copy.deepcopy(recipe.ingredients or [])
    replaced = False
    for item in new_rows:
        if isinstance(item, dict) and str(item.get("name") or "") == str(row.get("name") or ""):
            item["name"] = rep.food_name
            item["amount"] = f"{round(new_grams):g}"
            item["unit"] = "克"
            replaced = True
            break
    if not replaced:
        new_rows.append({"name": rep.food_name, "amount": f"{round(new_grams):g}", "unit": "克"})

    def _delta(attr: str) -> float:
        old_total = float(getattr(target, attr) or 0) * old_grams / 100.0
        new_total = float(getattr(rep, attr) or 0) * new_grams / 100.0
        return new_total - old_total

    servings = max(1.0, float(recipe.servings or 1))
    old = {
        "calories_kcal": float(recipe.calories_kcal or 0),
        "protein_g": float(recipe.protein_g or 0),
        "carbs_g": float(recipe.carbs_g or 0),
        "fat_g": float(recipe.fat_g or 0),
    }
    new = {
        "calories_kcal": max(0.0, old["calories_kcal"] + _delta("calories_kcal") / servings),
        "protein_g": max(0.0, old["protein_g"] + _delta("protein_g") / servings),
        "carbs_g": max(0.0, old["carbs_g"] + _delta("carbs_g") / servings),
        "fat_g": max(0.0, old["fat_g"] + _delta("fat_g") / servings),
    }
    return new_rows, new, old_grams


def replace_ingredient_preview(
    session: Session,
    recipe: Recipe,
    ingredient: str,
    replacement: str | None = None,
    *,
    exclude_terms: list[str] | None = None,
    user: User | None = None,
) -> dict[str, Any]:
    index = _find_ingredient_index(recipe, ingredient)
    if index is None:
        raise RecipeReplaceError(f"菜谱「{recipe.title}」里没有找到食材「{ingredient}」。")
    rows = recipe.ingredients or []
    row = rows[index]
    target_name = str(row.get("name") or "")
    target = find_food(session, target_name)
    if target is None:
        raise RecipeReplaceError(f"本地营养库没有「{target_name}」的营养数据，无法可靠重算；请手动处理。")
    terms = _all_avoid_terms(exclude_terms, user)
    suggestions = suggest_replacements(
        session, target.food_name, exclude_terms=terms, user=user
    )
    if replacement:
        rep = find_food(session, replacement)
        if rep is None:
            raise RecipeReplaceError(f"本地营养库没有找到替代食材「{replacement}」。")
    else:
        candidates = suggestions["candidates"]
        if not candidates:
            raise RecipeReplaceError("没有找到同类的合适替代；可以指定一个替代食材。")
        rep = find_food(session, candidates[0]["food_name"])
    if rep is None:
        raise RecipeReplaceError("替代食材不在营养库中。")
    if rep.food_name == target.food_name:
        raise RecipeReplaceError("替代食材不能和原食材相同。")
    label = _food_label(rep)
    if any(term.lower() in label for term in terms if term.strip()):
        raise RecipeReplaceError(f"「{rep.food_name}」含有你的过敏原或忌口，不能替换；请选择其他食材。")
    if _blocked_for_chronic(user, rep):
        raise RecipeReplaceError(f"「{rep.food_name}」与你的慢病饮食提醒冲突，不能替换；请选择其他食材。")
    for item in rows:
        if isinstance(item, dict) and str(item.get("name") or "").strip() == rep.food_name:
            raise RecipeReplaceError(f"菜谱里已经有「{rep.food_name}」，再替换会重复；请换另一个替代食材。")
    new_rows, new, old_grams = _apply_replacement(recipe, row, target, rep)
    old = {
        "calories_kcal": float(recipe.calories_kcal or 0),
        "protein_g": float(recipe.protein_g or 0),
        "carbs_g": float(recipe.carbs_g or 0),
        "fat_g": float(recipe.fat_g or 0),
    }
    new_grams_text = next((str(i.get("amount")) for i in new_rows if isinstance(i, dict) and i.get("name") == rep.food_name), "")
    try:
        new_grams_value = float(new_grams_text or 0)
    except ValueError:
        new_grams_value = 0.0
    change_pct = round(abs(new["calories_kcal"] - old["calories_kcal"]) / old["calories_kcal"] * 100, 2) if old["calories_kcal"] > 0 else 0.0
    new_steps = [
        str(step).replace(target_name, rep.food_name) for step in (recipe.steps or [])
    ]
    return {
        "recipe_id": recipe.id,
        "title": recipe.title,
        "replaced": target_name,
        "replacement": rep.food_name,
        "grams_before": round(old_grams, 1),
        "grams_after": new_grams_value,
        "ingredients": new_rows,
        "steps": new_steps,
        "old_per_serving": {k: round(v, 1) for k, v in old.items()},
        "new_per_serving": {k: round(v, 1) for k, v in new.items()},
        "calorie_change_pct": change_pct,
        "within_5_percent": change_pct <= 5.0,
        "suggestions": suggestions.get("candidates", []),
        "note": "营养按本地食物营养估计表重算，仅为估算；请结合份量与个人忌口确认。",
    }
