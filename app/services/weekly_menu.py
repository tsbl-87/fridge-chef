"""多样性优先的周餐单（聊天「一周/下周三餐」主路径）。

旧的 build_weekly_meal_plan 以「逐日宏量严格达标」为第一目标：在参考画像
或高热量目标下，只有少数大份量菜能达标，结果是 28 餐只有 10 道菜、每餐
接近 1000 kcal。这里把周餐单做成真正可执行的「一周菜谱」：

- 早餐 2 样（主食/奶蛋 + 蛋类/豆制品小菜），午餐「主菜 + 蔬菜/汤 + 主食」，
  晚餐「主菜 + 蔬菜/汤」；训练日另加一份加餐。
- 每道菜按菜谱的 1 份估算，不把一人餐放大成「多人份」。
- 优先全周不重复；候选不够时才按「最久没出现」轮换。
- 过敏/忌口/慢病过滤、训练日、收藏口味、优质蛋白偏好沿用现有引擎。
- 营养是估算参考，不承诺逐日精确达标；慢病日上限仍做校验。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from sqlmodel import Session, col, select

from app.models import PantryItem, Recipe, User
from app.services.favorite_profile import build_favorite_profile
from app.services.fitness import GOAL_LABELS, profile_direction, targets_for_user
from app.services.fitness_plan import (
    FitnessPlanError,
    _build_plan_entry,
    _macro_tolerances_ok,
    _recipe_blocked_for_user,
    _recipe_metrics,
    _slot_fit,
)
from app.services.food_nutrition import estimate_dish_profile
from app.services.medical_rules import evaluate_day_totals, recipe_risk_flags
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import recommend_recipes
from app.services.recipe_helper import scale_recipe

_WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_STAPLE_TITLE = re.compile(r"(饭|面|碗|粥|馒头|饼|红薯)")
_DROP_ORDER = ("staple", "dinner_veg", "lunch_veg", "breakfast_side", "snack", "dinner_main", "lunch_main")
_EXPENSIVE_HINTS = (
    "三文鱼", "牛腩", "牛柳", "牛排", "牛肉", "羊肉", "肥牛", "虾", "鲈鱼",
    "排骨", "蟹", "贝", "奶酪", "黄油", "鳕鱼",
)
_SUPPORTED_PREFERENCES = ("budget", "quick", "light")


def _daily_recipe(
    rid: int,
    title: str,
    *,
    calories: int,
    protein: float,
    carbs: float,
    fat: float,
    time_minutes: int,
    tags: tuple[str, ...],
    ingredients: list[dict[str, str]],
    allergens: tuple[str, ...] = (),
) -> Recipe:
    """家常早餐/主食：不是菜谱库条目，用于把周餐单补成日常可执行的三餐。"""
    return Recipe(
        id=rid,
        title=title,
        description="日常家常搭配",
        ingredients=ingredients,
        steps=["按家常做法处理食材，少油少盐，充分加热后食用。"],
        time_minutes=time_minutes,
        difficulty="easy",
        tags=list(tags),
        cuisine="家常",
        meal_scenes=list(tags),
        servings=1,
        calories_kcal=calories,
        protein_g=protein,
        carbs_g=carbs,
        fat_g=fat,
        goal_tags=["maintain"],
        flavor_tags=["清淡"],
        tasty_score=4.6,
        allergens=list(allergens),
    )


_DAILY_RECIPES: tuple[tuple[str, Recipe], ...] = (
    ("breakfast_base", _daily_recipe(
        -101, "白粥", calories=120, protein=2.5, carbs=25, fat=0.3, time_minutes=25,
        tags=("早餐", "主食"), ingredients=[{"name": "大米", "amount": "40", "unit": "g"}],
    )),
    ("breakfast_base", _daily_recipe(
        -102, "小米粥", calories=150, protein=4, carbs=30, fat=1.5, time_minutes=25,
        tags=("早餐", "主食"), ingredients=[{"name": "小米", "amount": "40", "unit": "g"}],
    )),
    ("breakfast_base", _daily_recipe(
        -103, "燕麦粥", calories=170, protein=6, carbs=28, fat=3.5, time_minutes=10,
        tags=("早餐", "主食"), ingredients=[{"name": "燕麦", "amount": "40", "unit": "g"}],
        allergens=("gluten",),
    )),
    ("breakfast_base", _daily_recipe(
        -104, "豆浆", calories=90, protein=8, carbs=6, fat=4, time_minutes=10,
        tags=("早餐", "饮品"), ingredients=[{"name": "黄豆", "amount": "30", "unit": "g"}],
        allergens=("soy",),
    )),
    ("breakfast_base", _daily_recipe(
        -105, "牛奶", calories=130, protein=7, carbs=12, fat=7, time_minutes=5,
        tags=("早餐", "饮品"), ingredients=[{"name": "牛奶", "amount": "250", "unit": "ml"}],
        allergens=("dairy",),
    )),
    ("breakfast_base", _daily_recipe(
        -106, "全麦面包", calories=160, protein=7, carbs=28, fat=2, time_minutes=5,
        tags=("早餐", "主食"), ingredients=[{"name": "全麦面包", "amount": "2", "unit": "片"}],
        allergens=("gluten",),
    )),
    ("breakfast_base", _daily_recipe(
        -107, "包子", calories=360, protein=12, carbs=55, fat=8, time_minutes=15,
        tags=("早餐", "主食"), ingredients=[
            {"name": "面粉", "amount": "100", "unit": "g"},
            {"name": "蔬菜馅", "amount": "80", "unit": "g"},
        ], allergens=("gluten",),
    )),
    ("breakfast_base", _daily_recipe(
        -108, "小馄饨", calories=320, protein=14, carbs=45, fat=8, time_minutes=15,
        tags=("早餐", "主食"), ingredients=[
            {"name": "馄饨皮", "amount": "80", "unit": "g"},
            {"name": "肉馅", "amount": "50", "unit": "g"},
        ], allergens=("gluten", "egg"),
    )),
    ("breakfast_base", _daily_recipe(
        -109, "玉米", calories=150, protein=5, carbs=30, fat=2, time_minutes=20,
        tags=("早餐", "主食"), ingredients=[{"name": "玉米", "amount": "1", "unit": "根"}],
    )),
    ("breakfast_side", _daily_recipe(
        -111, "水煮蛋", calories=78, protein=6.5, carbs=0.6, fat=5, time_minutes=8,
        tags=("早餐", "蛋白"), ingredients=[{"name": "鸡蛋", "amount": "1", "unit": "个"}],
        allergens=("egg",),
    )),
    ("breakfast_side", _daily_recipe(
        -112, "茶叶蛋", calories=80, protein=6.5, carbs=1, fat=5, time_minutes=10,
        tags=("早餐", "蛋白"), ingredients=[{"name": "鸡蛋", "amount": "1", "unit": "个"}],
        allergens=("egg",),
    )),
    ("staple", _daily_recipe(
        -121, "米饭", calories=200, protein=4.5, carbs=45, fat=0.5, time_minutes=20,
        tags=("主食",), ingredients=[{"name": "大米", "amount": "75", "unit": "g"}],
    )),
    ("staple", _daily_recipe(
        -122, "杂粮饭", calories=210, protein=5.5, carbs=44, fat=1.5, time_minutes=25,
        tags=("主食",), ingredients=[{"name": "杂粮米", "amount": "75", "unit": "g"}],
    )),
    ("staple", _daily_recipe(
        -123, "馒头", calories=220, protein=7, carbs=45, fat=1, time_minutes=20,
        tags=("主食",), ingredients=[{"name": "面粉", "amount": "80", "unit": "g"}],
        allergens=("gluten",),
    )),
    ("staple", _daily_recipe(
        -124, "杂粮馒头", calories=210, protein=7, carbs=43, fat=1.2, time_minutes=20,
        tags=("主食",), ingredients=[{"name": "杂粮面", "amount": "80", "unit": "g"}],
        allergens=("gluten",),
    )),
)


def _breakfast_base(recipe: Recipe) -> bool:
    tags = set(recipe.tags or []) | set(recipe.meal_scenes or [])
    return "早餐" in tags


def _is_dessert(recipe: Recipe) -> bool:
    return "甜品" in (recipe.tags or [])


def _is_expensive(recipe: Recipe) -> bool:
    names = " ".join(
        str(item.get("name") or "") for item in (recipe.ingredients or []) if isinstance(item, dict)
    )
    text = f"{recipe.title or ''} {names}"
    return any(hint in text for hint in _EXPENSIVE_HINTS)


def _protein_category(recipe: Recipe) -> str:
    title = (recipe.title or "").replace("鱼香", "")
    names = " ".join(
        str(item.get("name") or "")
        for item in (recipe.ingredients or [])
        if isinstance(item, dict)
    )
    text = f"{title} {names}"
    if "蛋" in title or "鸡蛋" in names:
        return "egg"
    if "鸡" in text:
        return "chicken"
    if "牛" in text:
        return "beef"
    if "羊" in text:
        return "lamb"
    if any(word in text for word in ("虾", "鱼", "蟹", "贝", "海鲜")):
        return "seafood"
    if any(word in text for word in ("排骨", "猪", "里脊", "肉丝", "培根", "火腿", "肉馅", "五花肉")):
        return "pork"
    if any(word in text for word in ("豆腐", "豆干", "鹰嘴豆", "黄豆", "豆皮", "腐竹")):
        return "soy"
    return "other"


def _score(row: dict[str, Any], goal: str) -> float:
    """偏好排序：收藏/目标/口味/蛋白优先，短暂加分，重炖菜轻微降权。"""
    recipe: Recipe = row["recipe"]
    score = (
        1.1 * float(row.get("goal_fit") or 0)
        + 0.8 * float(row.get("taste_fit") or 0)
        + 0.6 * float(row.get("protein_fit") or 0)
        + 0.35 * float(row.get("profile_fit") or 0)
        + 0.25 * float(row.get("rating_norm") or 0)
        + (0.8 if row.get("is_favorite") else 0)
    )
    score -= min(float(recipe.time_minutes or 45), 90) / 600.0
    # 默认就偏好家常、平价、不费时的菜，让通用周餐单先像“能照着过日子”的菜单。
    if _is_expensive(recipe):
        score -= 0.22
    if (recipe.time_minutes or 45) > 40:
        score -= 0.12
    if goal in {"lose_fat", "lose_weight", "body_recomp"} and (recipe.calories_kcal or 0) > 450:
        score -= 0.15
    return score


def _totals_of(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "calories_kcal": sum(int(item.get("calories_kcal") or 0) for item in entries),
        "protein_g": round(sum(float(item.get("protein_g") or 0) for item in entries), 1),
        "carbs_g": round(sum(float(item.get("carbs_g") or 0) for item in entries), 1),
        "fat_g": round(sum(float(item.get("fat_g") or 0) for item in entries), 1),
        "fiber_g": round(sum(float(item.get("fiber_g") or 0) for item in entries), 1),
        "added_sugar_g": round(sum(float(item.get("added_sugar_g") or 0) for item in entries), 1),
        "sodium_mg": round(sum(float(item.get("sodium_mg") or 0) for item in entries), 1),
        "purine_mg": round(sum(float(item.get("purine_mg") or 0) for item in entries), 1),
    }


def _weekly_shopping(
    entries: list[dict[str, Any]],
    recipes_by_id: dict[int, Recipe],
    pantry_names: list[str],
) -> dict[str, Any]:
    """按每道菜 1 份折算用量，汇总一周采购清单。"""
    totals: dict[tuple[str, str], float] = {}
    approximate: dict[str, str] = {}
    sources: dict[str, list[str]] = {}
    for entry in entries:
        recipe = recipes_by_id.get(int(entry.get("recipe_id") or 0))
        if recipe is None:
            continue
        scaled = scale_recipe(recipe, 1.0)
        for row in scaled.get("ingredients", []):
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            sources.setdefault(name, [])
            if recipe.title not in sources[name]:
                sources[name].append(recipe.title)
            amount = str(row.get("scaled_amount") or "")
            if row.get("scalable"):
                match = re.match(r"^(\d+(?:\.\d+)?)\s*(.*)$", amount)
                if match:
                    unit = match.group(2).strip() or "份"
                    key = (name, unit)
                    totals[key] = totals.get(key, 0.0) + float(match.group(1))
                    continue
            approximate[name] = amount or "按口味"
    have = {str(name).strip().lower() for name in pantry_names if str(name).strip()}
    items: list[dict[str, Any]] = []
    for (name, unit), quantity in totals.items():
        items.append({
            "name": name,
            "amount": f"{round(quantity, 2):g}",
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


def build_weekly_menu(
    session: Session,
    user: User,
    *,
    start_date: date | None = None,
    day_type: str | None = None,
    reference_mode: bool = False,
    preferences: Iterable[str] | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """生成 7 天家常餐单：多样性优先，安全过滤与偏好排序沿用现有引擎。"""
    targets = targets_for_user(user)
    if targets is None:
        raise FitnessPlanError("先完善身体档案里的性别、年龄、身高、体重和活动量，再生成周度食谱")
    start = start_date or date.today()
    prefs = {
        str(item) for item in (preferences or []) if str(item) in _SUPPORTED_PREFERENCES
    }
    seed_value = max(0, int(seed or 0))
    direction = profile_direction(user)
    chronic_fitness = bool(user.chronic_tags) and direction == "fitness"
    goal = (
        "maintain"
        if reference_mode or chronic_fitness or direction != "fitness"
        else (user.goal or "maintain")
    )
    goal_label = GOAL_LABELS.get(goal, goal)
    context = (
        build_nutrition_context(user, goal_override="maintain")
        if chronic_fitness or reference_mode
        else build_nutrition_context(user)
    )
    profile_favorites = build_favorite_profile(session, user.id or 0)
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
        favorite_recipe_ids=profile_favorites["favorite_ids"],
        favorite_profile=profile_favorites,
        prefer_high_quality_protein=bool(getattr(user, "prefer_high_quality_protein", True)),
        diversify=False,
    )
    profile_cache: dict[int, dict[str, Any]] = {}

    def dish_profile(recipe: Recipe) -> dict[str, Any]:
        rid = int(recipe.id or 0)
        if rid not in profile_cache:
            profile_cache[rid] = estimate_dish_profile(
                session,
                recipe.title or "",
                calories_kcal=float(recipe.calories_kcal or 0),
                protein_g=float(recipe.protein_g or 0),
                carbs_g=recipe.carbs_g,
                fat_g=recipe.fat_g,
            )
        return profile_cache[rid]

    allowed: list[dict[str, Any]] = []
    for row in rows:
        recipe = row["recipe"]
        if recipe.id is None:
            continue
        if user.chronic_tags:
            profile = dish_profile(recipe)
            flags = recipe_risk_flags(session, user, recipe, profile=profile)
            if _recipe_blocked_for_user(session, user, recipe, profile=profile, flags=flags):
                continue
        allowed.append(row)
    if len(allowed) < 7:
        raise FitnessPlanError("当前菜谱库可用菜太少，暂时无法生成一周餐单")

    def daily_ok(recipe: Recipe) -> bool:
        if set(recipe.allergens or []) & set(user.allergens or []):
            return False
        haystack = " ".join([
            recipe.title or "",
            " ".join(str(item.get("name") or "") for item in (recipe.ingredients or [])),
            " ".join(recipe.tags or []),
        ])
        if any(term and term in haystack for term in context.avoid_terms):
            return False
        if user.chronic_tags:
            profile = dish_profile(recipe)
            flags = recipe_risk_flags(session, user, recipe, profile=profile)
            if _recipe_blocked_for_user(session, user, recipe, profile=profile, flags=flags):
                return False
        return True

    daily_by_role: dict[str, list[dict[str, Any]]] = {}
    for role, recipe in _DAILY_RECIPES:
        if not daily_ok(recipe):
            continue
        daily_by_role.setdefault(role, []).append({
            "recipe": recipe,
            "daily_role": role,
            "goal_fit": 1.0,
            "taste_fit": 0.0,
            "rating_norm": 0.9,
            "profile_fit": None,
            "protein_fit": 0.0,
            "is_favorite": False,
            "reason": "日常家常搭配",
        })
    for role in daily_by_role:
        daily_by_role[role].sort(
            key=lambda row: (-_score(row, goal), row["recipe"].title)
        )

    def main_ok(recipe: Recipe) -> bool:
        if _breakfast_base(recipe) or _is_dessert(recipe):
            return False
        return (
            (recipe.calories_kcal or 0) >= 220
            and (recipe.protein_g or 0) >= 15
            and _slot_fit(recipe, "lunch") >= 0.9
        )

    def side_ok(recipe: Recipe) -> bool:
        if _breakfast_base(recipe) or _is_dessert(recipe):
            return False
        return (
            (recipe.calories_kcal or 0) <= 260
            and (recipe.time_minutes or 99) <= 15
            and (recipe.protein_g or 0) >= 6
            and ("蛋" in (recipe.title or "") or "豆腐" in (recipe.title or ""))
            and _slot_fit(recipe, "lunch") >= 0.9
        )

    def veg_ok(recipe: Recipe) -> bool:
        if _breakfast_base(recipe) or _is_dessert(recipe):
            return False
        return (recipe.calories_kcal or 0) <= 220 and _slot_fit(recipe, "lunch") >= 0.9

    def staple_ok(recipe: Recipe) -> bool:
        if _breakfast_base(recipe) or _is_dessert(recipe):
            return False
        return bool(_STAPLE_TITLE.search(recipe.title or "")) and _slot_fit(recipe, "lunch") >= 0.9

    def pool(predicate: Any) -> list[dict[str, Any]]:
        chosen = [row for row in allowed if predicate(row["recipe"])]
        chosen.sort(key=lambda row: (-_score(row, goal), row["recipe"].title))
        return chosen

    breakfast_pool = pool(_breakfast_base) + daily_by_role.get("breakfast_base", [])
    side_pool = pool(side_ok) + daily_by_role.get("breakfast_side", [])
    main_pool = pool(main_ok)
    if goal in {"lose_fat", "lose_weight", "gain_muscle", "body_recomp"}:
        from app.services.fitness_plan import _nutrition_ok

        goal_main = [
            row for row in main_pool
            if _nutrition_ok(row["recipe"], goal, float(row.get("goal_fit") or 0))
        ]
        if len(goal_main) >= 14:
            main_pool = goal_main
    veg_pool = pool(veg_ok)
    staple_pool = pool(staple_ok) + daily_by_role.get("staple", [])
    if "budget" in prefs:
        affordable = [row for row in main_pool if not _is_expensive(row["recipe"])]
        if len(affordable) >= 14:
            main_pool = affordable
    if "quick" in prefs:
        fast = [row for row in main_pool if (row["recipe"].time_minutes or 99) <= 25]
        if len(fast) >= 14:
            main_pool = fast
    if "light" in prefs:
        light = [row for row in main_pool if (row["recipe"].calories_kcal or 0) <= 450]
        if len(light) >= 14:
            main_pool = light
    if "quick" in prefs:
        fast_staples = [row for row in staple_pool if (row["recipe"].time_minutes or 99) <= 20]
        if fast_staples:
            staple_pool = fast_staples
    if not breakfast_pool or not main_pool or not veg_pool:
        raise FitnessPlanError("当前菜谱库可用菜太少，暂时无法生成一周餐单")

    usage: dict[int, int] = {}
    last_day: dict[int, int] = {}

    def choose(
        candidates: list[dict[str, Any]],
        day_index: int,
        avoid_categories: set[str] | None = None,
    ) -> dict[str, Any] | None:
        if not candidates:
            return None
        best: dict[str, Any] | None = None
        best_penalty = float("inf")
        for order, row in enumerate(candidates):
            rid = int(row["recipe"].id)
            penalty = usage.get(rid, 0) * 10000.0
            if rid in last_day and day_index - last_day[rid] <= 2:
                penalty += 500.0
            if avoid_categories and _protein_category(row["recipe"]) in avoid_categories:
                penalty += 1500.0
            jitter = 0.0
            if seed_value:
                jitter = ((seed_value * 2654435761 + rid * 40503) & 0xFFFF) / 65535.0 * 0.45
            penalty -= _score(row, goal) + jitter
            penalty += order * 0.001
            if penalty < best_penalty:
                best_penalty = penalty
                best = row
        if best is not None:
            rid = int(best["recipe"].id)
            usage[rid] = usage.get(rid, 0) + 1
            last_day[rid] = day_index
        return best

    def make_entry(row: dict[str, Any], slot: str, component: str) -> dict[str, Any]:
        recipe: Recipe = row["recipe"]
        meta = _recipe_metrics(recipe, dish_profile(recipe))
        choice = {
            "row": row,
            "slot": slot,
            "target_kcal": float(recipe.calories_kcal or 1),
            "meta": meta,
        }
        entry = _build_plan_entry(
            choice, 1.0, user=user, goal=goal, goal_label=goal_label
        )
        entry["component"] = component
        if row.get("daily_role"):
            entry["tier"] = "daily"
            entry["tier_label"] = "日常家常搭配"
            entry["reason"] = "日常家常搭配"
        return entry

    training_count = user.training_days_per_week
    if direction != "fitness" or reference_mode:
        training_count = 0
    elif training_count is None:
        training_count = 3
    training_count = max(0, min(7, int(training_count or 0)))
    training_indices = (
        {round(i * 7 / training_count + 0.5) % 7 for i in range(training_count)}
        if training_count else set()
    )
    kinds: list[str] = []
    for offset in range(7):
        if direction != "fitness" or reference_mode:
            kinds.append("normal")
        elif day_type:
            kinds.append(day_type)
        else:
            kinds.append("training" if offset in training_indices else "rest")

    targets4 = {
        "calories_kcal": context.daily_calorie_target or 0,
        "protein_g": context.protein_target_g or 0,
        "carbs_g": context.carbs_target_g or 0,
        "fat_g": context.fat_target_g or 0,
    }
    days: list[dict[str, Any]] = []
    all_entries: list[dict[str, Any]] = []
    all_achieved = True
    for offset, kind in enumerate(kinds):
        entries: list[dict[str, Any]] = []
        day_main_categories: set[str] = set()
        base = choose(breakfast_pool, offset)
        if base:
            entries.append(make_entry(base, "breakfast", "breakfast_base"))
        side = choose(side_pool, offset)
        if side:
            entries.append(make_entry(side, "breakfast", "breakfast_side"))
        for component, slot, candidate_pool in (
            ("lunch_main", "lunch", main_pool),
            ("lunch_veg", "lunch", veg_pool),
            ("staple", "lunch", staple_pool),
            ("dinner_main", "dinner", main_pool),
            ("dinner_veg", "dinner", veg_pool),
        ):
            avoid = day_main_categories if component in {"lunch_main", "dinner_main"} else None
            picked = choose(candidate_pool, offset, avoid)
            if picked:
                if component in {"lunch_main", "dinner_main"}:
                    day_main_categories.add(_protein_category(picked["recipe"]))
                entries.append(make_entry(picked, slot, component))
        if kind == "training":
            snack = choose(breakfast_pool, offset)
            if snack:
                entries.append(make_entry(snack, "snack", "snack"))

        if user.chronic_tags:
            for _ in range(len(entries)):
                total_now = _totals_of(entries)
                warnings_now = evaluate_day_totals(user, total_now)
                if not any(flag.get("level") == "danger" for flag in warnings_now):
                    break
                removed = False
                for component in _DROP_ORDER:
                    index = next(
                        (i for i, item in enumerate(entries) if item.get("component") == component),
                        None,
                    )
                    if index is not None and len(entries) > 1:
                        entries.pop(index)
                        removed = True
                        break
                if not removed:
                    raise FitnessPlanError("当前菜谱库无法生成满足慢病日上限的一周餐单")
            if any(
                flag.get("level") == "danger"
                for flag in evaluate_day_totals(user, _totals_of(entries))
            ):
                raise FitnessPlanError("当前菜谱库无法生成满足慢病日上限的一周餐单")

        totals = _totals_of(entries)
        warnings = evaluate_day_totals(user, totals) if user.chronic_tags else []
        achieved = bool(_macro_tolerances_ok(totals, targets4)) and not any(
            flag.get("level") == "danger" for flag in warnings
        )
        if not achieved:
            all_achieved = False
        day_date = start + timedelta(days=offset)
        days.append({
            "date": day_date.isoformat(),
            "weekday": day_date.weekday(),
            "weekday_label": _WEEKDAY_LABELS[day_date.weekday()],
            "day_type": kind,
            "day_type_label": {"training": "训练日", "rest": "休息日", "normal": "普通日"}.get(kind, kind),
            "meals": entries,
            "totals": totals,
            "targets": {
                "daily_calories_kcal": context.daily_calorie_target,
                "protein_g": context.protein_target_g,
                "fat_g": context.fat_target_g,
                "carbs_g": context.carbs_target_g,
                "meal_kcal_min": context.meal_kcal_min,
                "meal_kcal_max": context.meal_kcal_max,
            },
            "plan_checks": {
                "target_achieved": achieved,
                "macros_target_achieved": achieved,
                "partial": bool(user.chronic_tags and not achieved),
                "overall_status": "fully_achieved" if achieved else "not_achieved",
            },
            "health_warnings": warnings,
        })
        all_entries.extend(entries)

    avg = {
        key: round(sum(float(day["totals"].get(key) or 0) for day in days) / 7, 1)
        for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g")
    }
    unique_titles = {meal.get("title") for meal in all_entries}
    variety_limited = len(unique_titles) < 14
    pantry_names = list(
        session.exec(select(PantryItem.name).where(PantryItem.user_id == user.id)).all()
    ) if user.id is not None else []
    recipes_by_id = {int(recipe.id): recipe for recipe in recipes if recipe.id is not None}
    for _role, recipe in _DAILY_RECIPES:
        recipes_by_id[int(recipe.id)] = recipe
    shopping = _weekly_shopping(all_entries, recipes_by_id, pantry_names)
    preference_notes: list[str] = []
    if "budget" in prefs:
        preference_notes.append("已优先家常平价食材，减少三文鱼、牛羊肉、虾等贵价主菜")
    if "quick" in prefs:
        preference_notes.append("主菜优先 25 分钟内能完成的快手菜")
    if "light" in prefs:
        preference_notes.append("主菜优先 450 kcal 以内的低卡清淡菜")
    note = "按早餐 2 样、午餐主菜+蔬菜/汤+主食、晚餐主菜+蔬菜/汤的家常搭配思路生成；每道菜按菜谱参考量估算，可按自己的食量微调主食。"
    if preference_notes:
        note += " " + "；".join(preference_notes) + "。"
    result: dict[str, Any] = {
        "scope": "week",
        "planner": "variety_first_v1",
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=6)).isoformat(),
        "training_days_per_week": training_count,
        "goal": goal,
        "goal_label": goal_label,
        "days": days,
        "average_totals": avg,
        "targets": days[0]["targets"] if days else {},
        "all_days_fully_achieved": all_achieved and not reference_mode,
        "overall_status": "reference_menu" if reference_mode else ("fully_achieved" if all_achieved else "partial"),
        "variety_limited": variety_limited,
        "variety_note": (
            "当前限制下可用菜较少，部分菜在一周内重复；可在「我的收藏」或菜谱里换掉不想吃的。"
            if variety_limited else ""
        ),
        "unique_recipe_count": len(unique_titles),
        "total_recipe_items": len(all_entries),
        "shopping_list": shopping,
        "applied_preferences": sorted(prefs),
        "note": note,
        "disclaimer": "营养数字为估算，仅供参考；不构成医疗诊断、治疗方案或专业处方。",
    }
    return result
