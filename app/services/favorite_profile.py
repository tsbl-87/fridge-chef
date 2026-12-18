"""从收藏自动提取口味 / 食材 / 做法 / 营养画像，并参与推荐排序（T-99/T-100）。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlmodel import Session, select

from app.models import Favorite, Recipe
from app.services.fitness import GOAL_LABELS

_SEASONINGS = {"盐", "食盐", "油", "食用油", "水", "清水", "糖", "白糖", "生抽", "老抽", "料酒", "醋", "淀粉", "胡椒粉"}
_NUTRITION_TAGS = {"低卡", "低脂", "高蛋白", "轻食", "健身", "减脂", "增肌", "解馋"}
_CUISINE_TAGS = {"川菜", "粤菜", "湘菜", "鲁菜", "苏菜", "浙菜", "闽菜", "徽菜", "东北菜", "西北菜", "西餐", "日料", "韩餐"}
_METHOD_WORDS = ("蒸", "炖", "炒", "煮", "煎", "烤", "拌", "焖", "卤", "炸")


def _names(values: Any) -> list[str]:
    result: list[str] = []
    for value in values or []:
        text = str(value or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def _recipe_ingredients(recipe: Recipe) -> list[str]:
    names: list[str] = []
    for ingredient in recipe.ingredients or []:
        name = ingredient.get("name") if isinstance(ingredient, dict) else getattr(ingredient, "name", "")
        text = str(name or "").strip()
        if text and text not in _SEASONINGS and text not in names:
            names.append(text)
    return names


def _recipe_methods(recipe: Recipe) -> set[str]:
    text = f"{recipe.title or ''} {' '.join(recipe.steps or [])}"
    return {word for word in _METHOD_WORDS if word in text}


def _top(counter: Counter, limit: int = 5) -> list[str]:
    return [name for name, _count in counter.most_common(limit)]


def build_favorite_profile(session: Session, user_id: int) -> dict[str, Any]:
    favorites = list(
        session.exec(
            select(Favorite).where(Favorite.user_id == user_id).order_by(Favorite.id)  # type: ignore[arg-type]
        ).all()
    )
    flavors: Counter = Counter()
    ingredients: Counter = Counter()
    cuisines: Counter = Counter()
    methods: Counter = Counter()
    nutrition: Counter = Counter()
    favorite_ids: list[int] = []

    for favorite in favorites:
        recipe = session.get(Recipe, favorite.recipe_id)
        if recipe is None:
            continue
        favorite_ids.append(favorite.recipe_id)
        flavors.update(_names(recipe.flavor_tags))
        ingredients.update(_recipe_ingredients(recipe))
        methods.update(_recipe_methods(recipe))
        for tag in _names(recipe.tags):
            if tag in _CUISINE_TAGS:
                cuisines[tag] += 1
            if tag in _NUTRITION_TAGS:
                nutrition[tag] += 1
        for goal in _names(recipe.goal_tags):
            label = GOAL_LABELS.get(goal)
            if label and label not in {"保持"}:
                nutrition[label] += 1

    top_flavors = _top(flavors)
    top_ingredients = _top(ingredients)
    top_cuisines = _top(cuisines)
    top_methods = _top(methods)
    top_nutrition = _top(nutrition)
    summary_parts: list[str] = []
    if top_flavors:
        summary_parts.append("口味偏好：" + "、".join(top_flavors))
    if top_ingredients:
        summary_parts.append("常用食材：" + "、".join(top_ingredients[:4]))
    if top_cuisines:
        summary_parts.append("菜系：" + "、".join(top_cuisines))
    if top_methods:
        summary_parts.append("做法：" + "、".join(top_methods))
    if top_nutrition:
        summary_parts.append("营养标签：" + "、".join(top_nutrition))
    summary = "；".join(summary_parts) + "。" if summary_parts else "还没有收藏，暂时没有口味画像。"
    return {
        "favorite_count": len(favorite_ids),
        "favorite_ids": favorite_ids,
        "top_flavors": top_flavors,
        "top_ingredients": top_ingredients,
        "top_cuisines": top_cuisines,
        "top_methods": top_methods,
        "top_nutrition_tags": top_nutrition,
        "summary": summary,
    }


def _overlap(profile_values: list[str], recipe_values: list[str] | set[str]) -> float:
    wanted = {str(value).strip() for value in profile_values if str(value).strip()}
    if not wanted:
        return 0.0
    present = {str(value).strip() for value in recipe_values if str(value).strip()}
    return len(wanted & present) / len(wanted)


def favorite_profile_fit(recipe: Recipe, profile: dict[str, Any] | None) -> float | None:
    if not profile or not profile.get("favorite_count"):
        return None
    parts: list[float] = []
    if profile.get("top_flavors"):
        parts.append(0.45 * _overlap(profile["top_flavors"], _names(recipe.flavor_tags)))
    if profile.get("top_ingredients"):
        parts.append(0.35 * _overlap(profile["top_ingredients"], _recipe_ingredients(recipe)))
    if profile.get("top_methods"):
        parts.append(0.20 * _overlap(profile["top_methods"], sorted(_recipe_methods(recipe))))
    return round(sum(parts), 3) if parts else None
