"""常见菜品参考库：用户自己的菜谱库为空时，聊天也能给出具体中文菜名。

数据来自 data/common_dishes.json，只读，不写入用户菜谱、不参与菜谱库检索。
排序口径：先按用户真的爱吃的（收藏口味/常做食材/常提菜名），没有偏好时按大众接受度，
同时保证每轮推荐里有蛋白、有蔬菜，不整轮都是重油重口。
"""

from __future__ import annotations

import functools
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.models import User
from app.services.nutrition_context import build_nutrition_context

_CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "common_dishes.json"
_SEASONINGS = {
    "盐", "食盐", "油", "食用油", "水", "清水", "糖", "白糖", "生抽", "老抽",
    "料酒", "醋", "淀粉", "胡椒粉", "葱", "姜", "蒜", "香油",
}
_METHODS = ("蒸", "炖", "炒", "煮", "煎", "烤", "拌", "焖", "炸", "烧")
_VEG_WORDS = (
    "菠菜", "生菜", "西兰花", "黄瓜", "茄子", "番茄", "西红柿", "冬瓜", "木耳",
    "包菜", "香菇", "土豆", "玉米", "胡萝卜", "青菜", "韭菜", "豆腐",
)
_HEAVY_WORDS = ("红烧", "回锅", "糖醋", "炸", "干锅", "香辣", "麻辣", "肥牛", "五花")
_MEDICAL_AVOID_WORDS = ("辣", "炸", "回锅", "五花", "肥牛", "红烧肉", "糖醋")


@functools.lru_cache(maxsize=1)
def _catalog() -> tuple[dict[str, Any], ...]:
    try:
        raw = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    items = raw.get("dishes") if isinstance(raw, dict) else raw
    return tuple(
        dict(item) for item in (items or [])
        if isinstance(item, dict) and str(item.get("title") or "").strip()
    )


def _ingredient_names(dish: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for ingredient in dish.get("ingredients") or []:
        name = ingredient.get("name") if isinstance(ingredient, dict) else ingredient
        text = str(name or "").strip()
        if text and text not in names:
            names.append(text)
    return names


def _main_ingredients(dish: dict[str, Any]) -> list[str]:
    return [name for name in _ingredient_names(dish) if name not in _SEASONINGS]


def _methods(dish: dict[str, Any]) -> set[str]:
    title = str(dish.get("title") or "")
    return {word for word in _METHODS if word in title}


def _has_veg(dish: dict[str, Any]) -> bool:
    text = str(dish.get("title") or "") + " ".join(_main_ingredients(dish))
    return any(word in text for word in _VEG_WORDS)


def _allergen_terms(user: User) -> list[str]:
    terms: list[str] = [str(item) for item in (user.allergens or []) if str(item).strip()]
    terms.extend(str(item) for item in (user.dietary_restrictions or []) if str(item).strip())
    try:
        context = build_nutrition_context(user)
        terms.extend(context.avoid_terms)
    except Exception:  # noqa: BLE001 - 档案不完整时只按用户填写的字面过滤
        pass
    return list(dict.fromkeys(term.strip() for term in terms if term and term.strip()))


def _blocked(dish: dict[str, Any], avoid_terms: Sequence[str], *, medical: bool) -> bool:
    title = str(dish.get("title") or "")
    names = _ingredient_names(dish)
    text = title + " " + " ".join(names)
    codes = {str(code).lower() for code in (dish.get("allergens") or [])}
    for term in avoid_terms:
        needle = str(term).strip().lower()
        if not needle:
            continue
        if needle in codes:
            return True
        if needle in text.lower():
            return True
    if medical and any(word in text for word in _MEDICAL_AVOID_WORDS):
        return True
    return False


def _preference_fit(dish: dict[str, Any], profile: dict[str, Any] | None) -> float:
    """和用户收藏的口味/食材/做法重合度 0~1；没有收藏时返回 0。"""
    if not profile or not profile.get("favorite_count"):
        return 0.0
    flavors = {str(value) for value in (dish.get("flavor_tags") or []) if str(value).strip()}
    ingredients = set(_main_ingredients(dish))
    methods = _methods(dish)
    parts: list[float] = []
    top_flavors = set(profile.get("top_flavors") or [])
    top_ingredients = set(profile.get("top_ingredients") or [])
    top_methods = set(profile.get("top_methods") or [])
    if top_flavors:
        parts.append(0.4 * len(flavors & top_flavors) / len(top_flavors))
    if top_ingredients:
        parts.append(0.4 * len(ingredients & top_ingredients) / len(top_ingredients))
    if top_methods:
        parts.append(0.2 * len(methods & top_methods) / len(top_methods))
    return sum(parts)


def _score(
    dish: dict[str, Any],
    *,
    profile: dict[str, Any] | None,
    taste_prefs: Sequence[str],
    query: str,
) -> float:
    popularity = min(1.0, float(dish.get("tasty_score") or 3.5) / 5)
    score = 2.0 * popularity
    # 营养均衡：有蛋白、有蔬菜各加一点，避免整轮都是主食或纯肉。
    if float(dish.get("protein_g") or 0) >= 12:
        score += 0.8
    if _has_veg(dish):
        score += 0.8
    if float(dish.get("calories_kcal") or 0) > 650:
        score -= 0.4
    pref = _preference_fit(dish, profile)
    score += 3.0 * pref
    flavors = {str(value) for value in (dish.get("flavor_tags") or [])}
    if taste_prefs and flavors & set(taste_prefs):
        score += 1.2
    if query:
        title = str(dish.get("title") or "")
        if title and title in query:
            score += 3.0
        hits = [name for name in _main_ingredients(dish) if name and name in query]
        if hits:
            score += 1.5 + 0.5 * min(3, len(hits))
    return score


def _reason(dish: dict[str, Any], profile: dict[str, Any] | None, used: set[str]) -> str:
    """每条推荐给一句不同的理由：优先用最能说明这道菜的规则，重复了就换下一条。"""
    protein = float(dish.get("protein_g") or 0)
    minutes = int(dish.get("time_minutes") or 0)
    mains = _main_ingredients(dish)
    candidates = []
    if _preference_fit(dish, profile) >= 0.3:
        candidates.append("和你平时爱吃的口味接近")
    if "汤" in str(dish.get("title") or ""):
        candidates.append("有汤有菜，一顿更完整")
    if minutes and minutes <= 15:
        candidates.append("快手家常，下班也能做")
    if _has_veg(dish) and protein >= 12:
        candidates.append("有蛋白也有蔬菜，搭着吃更均衡")
    if protein >= 20:
        candidates.append("蛋白给得足")
    candidates.append(f"以{mains[0]}为主的家常做法" if mains else "家常常见做法")
    for text in candidates:
        if text not in used:
            return text
    return candidates[-1]


def recommend_common_dishes(
    user: User,
    *,
    limit: int = 3,
    query: str = "",
    profile: dict[str, Any] | None = None,
    taste_prefs: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """返回常见菜品推荐（已按过敏原/忌口过滤）。没有可用数据时返回空列表。"""
    dishes = _catalog()
    if not dishes or limit <= 0:
        return []
    direction = getattr(user, "profile_direction", "healthy") or "healthy"
    avoid_terms = _allergen_terms(user)
    prefs = list(taste_prefs if taste_prefs is not None else (user.taste_prefs or []))
    scored: list[tuple[float, dict[str, Any]]] = []
    for dish in dishes:
        if _blocked(dish, avoid_terms, medical=direction == "medical"):
            continue
        scored.append((_score(dish, profile=profile, taste_prefs=prefs, query=query), dish))
    if not scored:
        return []
    scored.sort(key=lambda row: (-row[0], str(row[1].get("title"))))

    picked: list[dict[str, Any]] = []
    used_methods: set[str] = set()
    used_main: set[str] = set()
    used_cuisines: set[str] = set()
    allow_spicy = any("辣" in str(item) for item in prefs)
    spicy_count = 0
    for _score_value, dish in scored:
        methods = _methods(dish) or {"其他"}
        main = set(_main_ingredients(dish))
        if picked and (methods <= used_methods and main & used_main):
            continue
        cuisine = str(dish.get("cuisine") or "")
        spicy = any("辣" in str(tag) for tag in (dish.get("flavor_tags") or []))
        if picked and cuisine and cuisine in used_cuisines and len(scored) > limit:
            continue
        if spicy and not allow_spicy and spicy_count >= 1:
            continue
        picked.append(dish)
        used_methods |= methods
        used_main |= main
        used_cuisines.add(cuisine)
        spicy_count += int(spicy)
        if len(picked) >= limit:
            break
    if len(picked) < limit:
        for _score_value, dish in scored:
            if dish not in picked:
                picked.append(dish)
            if len(picked) >= limit:
                break

    rows: list[dict[str, Any]] = []
    used_reasons: set[str] = set()
    for dish in picked[:limit]:
        protein = float(dish.get("protein_g") or 0)
        pieces = [f"{int(dish.get('calories_kcal') or 0)} kcal", f"蛋白 {protein:g} g"]
        if dish.get("time_minutes"):
            pieces.append(f"约 {int(dish['time_minutes'])} 分钟")
        reason = _reason(dish, profile, used_reasons)
        used_reasons.add(reason)
        rows.append({
            "title": str(dish.get("title")),
            "calories_kcal": int(dish.get("calories_kcal") or 0),
            "protein_g": protein,
            "carbs_g": float(dish.get("carbs_g") or 0),
            "fat_g": float(dish.get("fat_g") or 0),
            "time_minutes": int(dish.get("time_minutes") or 0),
            "ingredients": _main_ingredients(dish),
            "allergens": list(dish.get("allergens") or []),
            "reason": reason + "；" + "，".join(pieces),
        })
    return rows


def needs_diet_question(user: User) -> bool:
    """档案里还没填过敏原和忌口时，推荐后主动问一次。"""
    has_allergens = any(str(item).strip() for item in (user.allergens or []))
    has_restrictions = any(str(item).strip() for item in (user.dietary_restrictions or []))
    return not has_allergens and not has_restrictions


def dish_line(index: int, dish: dict[str, Any]) -> str:
    return f"{index}. {dish['title']}（{dish['reason']}）"
