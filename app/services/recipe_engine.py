"""推荐引擎：食材匹配、目标匹配、口味、解馋预算（T-16，纯本地可单测）。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from app.models import Recipe


def _norm(name: str) -> str:
    return " ".join(str(name).split()).lower()


def _ingredient_names(recipe: Recipe) -> list[str]:
    """取菜谱用料名（去重、去空白、保持原顺序）。"""
    out: list[str] = []
    seen: set[str] = set()
    for ing in recipe.ingredients or []:
        if isinstance(ing, dict):
            name = ing.get("name")
        else:
            name = getattr(ing, "name", None)
        if not name:
            continue
        key = _norm(name)
        if key not in seen:
            seen.add(key)
            out.append(str(name).strip())
    return out


def _name_set(names: Iterable[str]) -> set[str]:
    return {_norm(n) for n in names if n and str(n).strip()}


def _has_avoid_term(recipe: Recipe, avoid_terms: Sequence[str]) -> bool:
    names = _ingredient_names(recipe)
    title = _norm(recipe.title or "")
    for term in avoid_terms:
        needle = _norm(str(term))
        if not needle:
            continue
        if needle in title:
            return True
        for name in names:
            normalized = _norm(name)
            if needle in normalized or normalized in needle:
                return True
    return False


def match_recipe(recipe: Recipe, pantry_names: Iterable[str]) -> tuple[list[str], list[str], float]:
    """返回 (matched, missing, match_score)。"""
    names = _ingredient_names(recipe)
    have = _name_set(pantry_names)
    matched = [n for n in names if _norm(n) in have]
    missing = [n for n in names if _norm(n) not in have]
    score = len(matched) / len(names) if names else 0.0
    return matched, missing, score


def goal_fit(recipe: Recipe, goal: str | None) -> float:
    """目标匹配 0~1：标签命中 1.0，否则按营养粗算。"""
    if not goal:
        return 0.0
    g = goal.lower()
    tags = {str(t).lower() for t in (recipe.goal_tags or [])}
    if g in tags:
        return 1.0

    protein = recipe.protein_g or 0
    kcal = recipe.calories_kcal or 0
    if g == "gain_muscle":
        return 0.8 if protein >= 20 else 0.6 if protein >= 15 else 0.3
    if g in {"lose_fat", "lose_weight"}:
        if kcal <= 350 and protein >= 15:
            return 0.8
        return 0.6 if kcal <= 350 else 0.2
    if g == "gain_weight":
        return 0.8 if kcal >= 400 else 0.4
    return 0.5  # body_recomp / maintain 等


def taste_fit(recipe: Recipe, taste_prefs: Sequence[str] | None) -> float | None:
    if not taste_prefs:
        return None
    prefs = _name_set(taste_prefs)
    tags = _name_set(recipe.flavor_tags or [])
    return len(prefs & tags) / max(1, len(prefs))


def rating_norm(recipe: Recipe) -> float:
    """用户评分优先（rating_avg/5），没人评过就用 tasty_score/5。"""
    if recipe.rating_count and recipe.rating_avg is not None:
        return max(0.0, min(1.0, recipe.rating_avg / 5))
    return max(0.0, min(1.0, (recipe.tasty_score or 0) / 5))


def recommend_recipes(
    recipes: Sequence[Recipe],
    pantry_names: Iterable[str],
    *,
    limit: int = 3,
    max_time_minutes: int | None = None,
    goal: str | None = None,
    extra_ingredients: Sequence[str] | None = None,
    taste_prefs: Sequence[str] | None = None,
    craving: bool = False,
    remaining_kcal: float | None = None,
    exclude_allergens: Sequence[str] | None = None,
    exclude_ingredient_terms: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """返回排序后的推荐条目（每项含 recipe / 分数 / 匹配 / 缺料）。"""
    if limit <= 0:
        return []
    if craving and remaining_kcal is not None and remaining_kcal <= 0:
        return []

    extra = list(extra_ingredients or [])
    extra_set = _name_set(extra)
    banned = _name_set(exclude_allergens or [])
    avoid_terms = [str(term).strip() for term in (exclude_ingredient_terms or []) if str(term).strip()]
    want_taste = bool(taste_prefs)

    rows: list[dict[str, Any]] = []
    for recipe in recipes:
        if max_time_minutes is not None and recipe.time_minutes > max_time_minutes:
            continue
        if craving and remaining_kcal is not None and (recipe.calories_kcal or 0) > remaining_kcal:
            continue
        if banned and (_name_set(recipe.allergens or []) & banned):
            continue
        if avoid_terms and _has_avoid_term(recipe, avoid_terms):
            continue

        matched, missing, mscore = match_recipe(recipe, pantry_names)
        gfit = goal_fit(recipe, goal)
        tfit = taste_fit(recipe, taste_prefs)
        rnorm = rating_norm(recipe)
        used = _name_set(_ingredient_names(recipe))
        wish = len(extra_set & used) / len(extra_set) if extra_set else 0.0

        if want_taste:
            total = 0.40 * mscore + 0.25 * (gfit if goal else 0.5) + 0.25 * (tfit or 0.0) + 0.10 * rnorm
        elif goal:
            total = 0.55 * mscore + 0.45 * gfit
        else:
            total = mscore

        if not missing:
            reason = "现有食材能覆盖全部主料"
        elif matched:
            reason = f"用上了 {len(matched)} 种现有食材，还差 {len(missing)} 种"
        else:
            reason = "现有食材还不够，可以先把它当作目标菜"

        rows.append({
            "recipe": recipe,
            "match_score": round(mscore, 3),
            "goal_fit": round(gfit, 3),
            "taste_fit": None if tfit is None else round(tfit, 3),
            "rating_norm": round(rnorm, 3),
            "wish_score": round(wish, 3),
            "matched_ingredients": matched,
            "missing_ingredients": missing,
            "reason": reason,
            "_total": total,
        })

    if extra_set:
        # 用户明确写了「还想吃」的食材：先保证这些菜排前面（AC-17a）。
        rows.sort(
            key=lambda row: (
                -row["wish_score"],
                -row["_total"],
                len(row["missing_ingredients"]),
                row["recipe"].time_minutes or 0,
                row["recipe"].title,
            )
        )
    else:
        rows.sort(
            key=lambda row: (
                -row["_total"],
                len(row["missing_ingredients"]),
                row["recipe"].time_minutes or 0,
                row["recipe"].title,
            )
        )
    for row in rows:
        row.pop("_total", None)
    return rows[:limit]
