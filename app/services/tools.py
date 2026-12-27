"""Function Calling 工具层（T-19）：只操作用户自己的数据，不接受 user_id 入参。"""

from __future__ import annotations

import datetime as dt
import json
import secrets
import time
from collections.abc import Callable
from datetime import date, datetime
from functools import partial
from typing import Any

import anyio
from pydantic import ValidationError
from sqlalchemy import desc, or_
from sqlmodel import Session, col, select

from app.models import (
    MealLog,
    PantryItem,
    Recipe,
    Reminder,
    ShoppingItem,
    User,
    WeightLog,
    utcnow,
)
from app.schemas import MealLogCreate
from app.services import fitness as fitness_service
from app.services import food_data as food_data_service
from app.services import user_memory as user_memory_service
from app.services import web as web_service
from app.services.ai_usage import ai_quota_guard, record_ai_usage_async
from app.services.exercise_engine import GOAL_LABELS as EXERCISE_GOAL_LABELS
from app.services.exercise_engine import SCENE_LABELS as EXERCISE_SCENE_LABELS
from app.services.exercise_engine import (
    load_exercises,
    normalize_scene,
)
from app.services.exercise_engine import recommend_scene_plans as _engine_recommend_scene_plans
from app.services.fitness_advice import build_daily_advice
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import recommend_recipes as _engine_recommend
from app.services.recipe_gen import (
    EMPTY_INGREDIENTS_ERROR,
    UNREASONABLE_INGREDIENTS_ERROR,
    RecipeDraft,
    RecipeGenerationError,
    generate_recipe_draft,
    has_main_ingredient,
)
from app.services.recipe_research import search_recipe_references

_RECIPE_SAVE_CONFIRMATIONS: dict[str, dict[str, Any]] = {}


class ToolError(Exception):
    """工具业务错误：会作为 {"error": "..."} 回给模型。"""


def _iso(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _recipe_summary(recipe: Recipe) -> dict[str, Any]:
    return {
        "id": recipe.id,
        "title": recipe.title,
        "description": recipe.description,
        "time_minutes": recipe.time_minutes,
        "difficulty": recipe.difficulty,
        "servings": recipe.servings,
        "calories_kcal": recipe.calories_kcal,
        "protein_g": recipe.protein_g,
        "carbs_g": recipe.carbs_g,
        "fat_g": recipe.fat_g,
        "goal_tags": recipe.goal_tags or [],
        "flavor_tags": recipe.flavor_tags or [],
        "tasty_score": recipe.tasty_score,
        "allergens": recipe.allergens or [],
        "is_custom": recipe.is_custom,
    }


def _recipe_detail(recipe: Recipe) -> dict[str, Any]:
    data = _recipe_summary(recipe)
    data.update({
        "ingredients": recipe.ingredients or [],
        "steps": recipe.steps or [],
        "tags": recipe.tags or [],
    })
    return data


def recommend_recipes(
    *,
    current_user: User,
    session: Session,
    limit: int = 3,
    max_time_minutes: int | None = None,
    goal: str | None = None,
    extra_ingredients: list[str] | None = None,
    taste: list[str] | None = None,
) -> dict[str, Any]:
    extra = [x.strip() for x in (extra_ingredients or []) if x and x.strip()]

    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id)
            )
        ).all()
    )
    context = build_nutrition_context(current_user, goal_override=goal or current_user.goal)
    rows = _engine_recommend(
        recipes,
        extra,
        limit=max(1, min(int(limit or 3), 10)),
        max_time_minutes=max_time_minutes,
        goal=goal or current_user.goal,
        extra_ingredients=extra,
        taste_prefs=taste if taste is not None else (current_user.taste_prefs or []),
        exclude_allergens=current_user.allergens or [],
        exclude_ingredient_terms=context.avoid_terms,
        prefer_high_quality_protein=bool(
            getattr(current_user, "prefer_high_quality_protein", True)
        ),
    )
    recommendations = []
    for row in rows:
        r = row["recipe"]
        recommendations.append({
            "recipe": _recipe_summary(r),
            "match_score": row["match_score"],
            "goal_fit": row["goal_fit"],
            "taste_fit": row["taste_fit"],
            "rating_norm": row["rating_norm"],
            "protein_fit": row["protein_fit"],
            "protein_badge": row.get("protein_badge") or "",
            "wish_score": row["wish_score"],
            "matched_ingredients": row["matched_ingredients"],
            "missing_ingredients": row["missing_ingredients"],
            "reason": row["reason"],
        })
    return {"count": len(recommendations), "recommendations": recommendations}


def get_recipe(*, current_user: User, session: Session, recipe_id: int) -> dict[str, Any]:
    recipe = session.get(Recipe, int(recipe_id))
    if recipe is None or (recipe.owner_id is not None and recipe.owner_id != current_user.id):
        raise ToolError("菜谱不存在或不属于你")
    return _recipe_detail(recipe)


@ai_quota_guard
async def _generate_recipe_async(
    *,
    current_user: User,
    session: Session,
    ingredients: list[str],
    extra_ingredients: list[str] | None = None,
    goal: str | None = None,
    cuisine: str | None = None,
    servings: int | None = None,
) -> dict[str, Any]:
    cleaned = [
        str(name).strip()
        for name in [*(ingredients or []), *(extra_ingredients or [])]
        if str(name).strip()
    ]
    if not cleaned:
        raise ToolError(EMPTY_INGREDIENTS_ERROR)
    if not has_main_ingredient(cleaned):
        raise ToolError(UNREASONABLE_INGREDIENTS_ERROR)
    if goal is not None and goal not in fitness_service.GOAL_LABELS:
        raise ToolError(f"未知目标：{goal}")
    user_id = current_user.id or 0
    chosen_goal = goal or current_user.goal
    goal_label = (
        fitness_service.GOAL_LABELS.get(chosen_goal, chosen_goal) if chosen_goal else None
    )
    references = await anyio.to_thread.run_sync(
        partial(
            search_recipe_references,
            ingredients=list(ingredients or []),
            extra_ingredients=extra_ingredients,
            goal_label=goal_label,
        )
    )
    context = build_nutrition_context(current_user, goal_override=goal)
    usages: list[tuple[str, dict | None]] = []

    def _collect_usage(model: str, usage: dict | None) -> None:
        usages.append((model, usage))

    try:
        draft = await generate_recipe_draft(
            ingredients=list(ingredients or []),
            extra_ingredients=extra_ingredients,
            goal=chosen_goal,
            cuisine=cuisine,
            servings=servings,
            context=context,
            research_references=references,
            prefer_high_quality_protein=bool(
                getattr(current_user, "prefer_high_quality_protein", True)
            ),
            on_usage=_collect_usage,
        )
    except RecipeGenerationError as exc:
        raise ToolError(str(exc)) from exc
    finally:
        for model, usage in usages:
            await record_ai_usage_async(
                session.get_bind(),
                user_id=user_id,
                operation="recipe_generate",
                model=model,
                usage=usage,
            )
    if cuisine:
        draft = draft.model_copy(update={"cuisine": cuisine.strip()[:30]})
    return {
        "draft": draft.model_dump(mode="json"),
        "saved": False,
        "notice": "这是菜谱草稿，还没有保存；用户要保存时把 draft 原样传给 save_custom_recipe。",
    }


def generate_recipe(
    *,
    current_user: User,
    session: Session,
    ingredients: list[str],
    extra_ingredients: list[str] | None = None,
    goal: str | None = None,
    cuisine: str | None = None,
    servings: int | None = None,
) -> dict[str, Any]:
    """T-151 agent 工具：生成菜谱草稿（不写库）。同步包装给 worker 线程里的工具执行器。"""
    try:
        return anyio.from_thread.run(
            partial(
                _generate_recipe_async,
                current_user=current_user,
                session=session,
                ingredients=ingredients,
                extra_ingredients=extra_ingredients,
                goal=goal,
                cuisine=cuisine,
                servings=servings,
            )
        )
    except RuntimeError as exc:
        # 单元测试可直接在同步上下文调用；agent 路径始终在 worker 线程里走上面的分支。
        if "worker thread" not in str(exc):
            raise
        return anyio.run(
            partial(
                _generate_recipe_async,
                current_user=current_user,
                session=session,
                ingredients=ingredients,
                extra_ingredients=extra_ingredients,
                goal=goal,
                cuisine=cuisine,
                servings=servings,
            )
        )


_DRAFT_RECIPE_FIELDS = (
    "title", "description", "ingredients", "steps", "step_images", "time_minutes", "difficulty",
    "servings", "calories_kcal", "protein_g", "carbs_g", "fat_g", "goal_tags",
    "cuisine", "meal_scenes",
)


def save_custom_recipe(
    *, current_user: User, session: Session, draft: dict[str, Any],
    require_confirmation: bool = False, confirmation_token: str | None = None,
) -> dict[str, Any]:
    """T-151 agent 工具：把 generate_recipe 的草稿保存为当前用户的「我的菜谱」。"""
    try:
        payload = RecipeDraft.model_validate(draft)
    except ValidationError as exc:
        raise ToolError(f"菜谱草稿校验失败：{exc.errors()[0].get('msg', '格式不对')}") from exc
    from types import SimpleNamespace

    from app.services.medical_rules import recipe_risk_flags
    from app.services.recipe_engine import _has_avoid_term

    context = build_nutrition_context(current_user)
    candidate = SimpleNamespace(
        title=payload.title,
        ingredients=[item.model_dump() for item in payload.ingredients],
        calories_kcal=payload.calories_kcal,
        protein_g=payload.protein_g,
        carbs_g=payload.carbs_g,
        fat_g=payload.fat_g,
    )
    if _has_avoid_term(candidate, context.avoid_terms):  # type: ignore[arg-type]
        raise ToolError("这份草稿含有你的过敏原或忌口食材，未保存；请先替换或重新生成。")
    risk_flags = recipe_risk_flags(session, current_user, candidate)  # type: ignore[arg-type]
    if risk_flags:
        titles = "；".join(str(flag.get("title") or flag.get("code")) for flag in risk_flags[:3])
        raise ToolError(f"这份草稿触发你的慢病饮食提醒（{titles}），未保存；请先调整食材或份量。")
    if require_confirmation:
        fingerprint = json.dumps(draft, sort_keys=True, ensure_ascii=False, default=str)
        now = time.monotonic()
        for key, value in list(_RECIPE_SAVE_CONFIRMATIONS.items()):
            if now - value["created"] > 900:
                _RECIPE_SAVE_CONFIRMATIONS.pop(key, None)
        if not confirmation_token:
            token = secrets.token_urlsafe(18)
            _RECIPE_SAVE_CONFIRMATIONS[token] = {
                "user_id": current_user.id, "fingerprint": fingerprint, "created": now,
            }
            return {
                "needs_confirmation": True,
                "confirmation_token": token,
                "saved": False,
                "message": "还没有保存。请先把菜名、用料和营养估算给用户看，得到用户明确同意后，再带 confirmation_token 调用 save_custom_recipe。",
            }
        saved_confirm = _RECIPE_SAVE_CONFIRMATIONS.get(str(confirmation_token))
        if (
            saved_confirm is None
            or saved_confirm["user_id"] != current_user.id
            or saved_confirm["fingerprint"] != fingerprint
        ):
            raise ToolError("保存确认已失效或菜谱草稿已变化；请重新提交给用户确认。")
        _RECIPE_SAVE_CONFIRMATIONS.pop(str(confirmation_token), None)
    values = payload.model_dump(include=set(_DRAFT_RECIPE_FIELDS))
    recipe = Recipe(**values, source="ai", owner_id=current_user.id, is_custom=True)
    session.add(recipe)
    session.commit()
    session.refresh(recipe)
    return {
        "saved": True,
        "id": recipe.id,
        "title": recipe.title,
        "message": "已保存到我的菜谱。",
        "recipe": _recipe_summary(recipe),
    }


def list_my_recipes(
    *, current_user: User, session: Session, limit: int = 20
) -> dict[str, Any]:
    """T-151 agent 工具：列出当前用户保存的自定义菜谱。"""
    safe_limit = max(1, min(int(limit or 20), 50))
    rows = list(
        session.exec(
            select(Recipe)
            .where(Recipe.owner_id == current_user.id)
            .order_by(desc(col(Recipe.id)))
            .limit(safe_limit)
        ).all()
    )
    return {"count": len(rows), "recipes": [_recipe_summary(row) for row in rows]}


def add_shopping_items(
    *, current_user: User, session: Session, items: list[dict[str, Any]]
) -> dict[str, Any]:
    if not isinstance(items, list) or not items:
        raise ToolError("items 不能为空")
    if len(items) > 50:
        raise ToolError("一次最多加 50 项")
    added = []
    for raw in items:
        if not isinstance(raw, dict):
            raise ToolError("每个 item 必须是对象")
        name = str(raw.get("name", "")).strip()
        if not name:
            raise ToolError("购物项 name 不能为空")
        quantity = raw.get("quantity")
        unit = raw.get("unit")
        item = ShoppingItem(
            user_id=current_user.id or 0,
            name=name,
            quantity=None if quantity is None else str(quantity),
            unit=None if unit is None else str(unit),
        )
        session.add(item)
        added.append(item)
    session.commit()
    for item in added:
        session.refresh(item)
    return {
        "count": len(added),
        "items": [{"id": i.id, "name": i.name, "quantity": i.quantity, "unit": i.unit} for i in added],
    }


def create_reminder(
    *,
    current_user: User,
    session: Session,
    text: str,
    remind_at: str,
    ingredient_id: int | None = None,
) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        raise ToolError("提醒内容不能为空")
    try:
        when = datetime.fromisoformat(str(remind_at).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolError("remind_at 需要 ISO 时间，例如 2026-12-18T09:00:00+08:00") from exc
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.UTC)
    if ingredient_id is not None:
        ingredient = session.get(PantryItem, int(ingredient_id))
        if ingredient is None or ingredient.user_id != current_user.id:
            raise ToolError("关联的食材不存在或不属于你")
    reminder = Reminder(
        user_id=current_user.id or 0,
        ingredient_id=ingredient_id,
        text=text,
        remind_at=when,
    )
    session.add(reminder)
    session.commit()
    session.refresh(reminder)
    return {
        "id": reminder.id,
        "text": reminder.text,
        "remind_at": reminder.remind_at.isoformat() if reminder.remind_at else None,
        "ingredient_id": reminder.ingredient_id,
    }


def web_search(
    *,
    current_user: User | None = None,
    session: Session | None = None,
    query: str,
    max_results: int = 5,
) -> dict[str, Any]:
    """实时联网搜索（Bing 网页结果）。只返回公开网页的标题 / 链接 / 摘要。"""
    try:
        return web_service.search_web(query, max_results=max_results)
    except web_service.WebError as exc:
        raise ToolError(f"联网搜索失败：{exc}") from exc


def search_food_data(
    *,
    current_user: User | None = None,
    session: Session | None = None,
    query: str,
    max_results: int = 5,
) -> dict[str, Any]:
    """查公开营养数据库 USDA FoodData Central；返回每 100g 能量/蛋白/碳水/脂肪和来源。"""
    try:
        return food_data_service.search_food_data(query, max_results=max_results)
    except food_data_service.FoodDataError as exc:
        raise ToolError(f"营养数据库查询失败：{exc}") from exc


def fetch_webpage(
    *,
    current_user: User | None = None,
    session: Session | None = None,
    url: str,
) -> dict[str, Any]:
    """读取公开网页正文；会拦截 localhost / 内网 / 云元数据地址。"""
    try:
        return web_service.fetch_webpage(url)
    except web_service.WebError as exc:
        raise ToolError(str(exc)) from exc


def web_lookup(
    *,
    current_user: User | None = None,
    session: Session | None = None,
    query: str | None = None,
    url: str | None = None,
    max_results: int = 5,
) -> dict[str, Any]:
    """联网查询统一入口：给 query 搜索并返回结果列表；给 url 读取网页正文。"""
    target_url = str(url or "").strip()
    if target_url:
        page = fetch_webpage(
            current_user=current_user,
            session=session,
            url=target_url,
        )
        page["mode"] = "page"
        return page
    text = str(query or "").strip()
    if not text:
        raise ToolError("query 或 url 至少给一个")
    result = web_search(
        current_user=current_user,
        session=session,
        query=text,
        max_results=max_results,
    )
    result["mode"] = "search"
    return result


def recommend_exercises(
    *,
    current_user: User,
    session: Session,
    goal: str | None = None,
    level: str | None = None,
    max_time_minutes: int | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    """按目标与记忆中的运动场景推荐；未记录场景时同时返回居家 / 健身房两套。"""
    chosen = goal or current_user.goal
    if not chosen:
        raise ToolError("还没有健身目标，先告诉我想增肌、减脂、塑形、增重、减肥还是保持")
    if chosen not in EXERCISE_GOAL_LABELS:
        raise ToolError("健身目标只能是增重 / 增肌 / 减肥 / 减脂 / 塑形 / 保持")
    if level not in (None, "beginner", "intermediate"):
        raise ToolError("level 只能是 beginner 或 intermediate")
    if max_time_minutes is not None and not (5 <= int(max_time_minutes) <= 180):
        raise ToolError("max_time_minutes 要在 5~180 分钟之间")
    return _engine_recommend_scene_plans(
        load_exercises(),
        chosen,
        scene=current_user.fitness_scene,
        level=level,
        max_time_minutes=max_time_minutes,
        limit=limit,
    )


def get_daily_fitness_advice(
    *,
    current_user: User,
    session: Session,
    goal: str | None = None,
    date: str | None = None,
    level: str | None = None,
    max_time_minutes: int | None = None,
) -> dict[str, Any]:
    """今天的健身建议：训练日 / 恢复日 + 动作 + 营养 / 恢复提示。"""
    chosen = goal or current_user.goal
    if not chosen:
        raise ToolError("还没有健身目标，先告诉我想增肌、减脂、塑形、增重、减肥还是保持")
    if chosen not in EXERCISE_GOAL_LABELS:
        raise ToolError("健身目标只能是增重 / 增肌 / 减肥 / 减脂 / 塑形 / 保持")
    if level not in (None, "beginner", "intermediate"):
        raise ToolError("level 只能是 beginner 或 intermediate")
    on = None
    if date:
        try:
            on = dt.date.fromisoformat(date)
        except ValueError as exc:
            raise ToolError("date 要写成 YYYY-MM-DD") from exc
    return build_daily_advice(
        chosen,
        on=on,
        level=level,
        max_time_minutes=max_time_minutes,
        scene=current_user.fitness_scene,
    )


def get_fitness_advice(
    *,
    current_user: User,
    session: Session,
    mode: str = "daily",
    goal: str | None = None,
    date: str | None = None,
    level: str | None = None,
    max_time_minutes: int | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    """运动推荐与今日健身建议统一入口；mode=exercises / daily。"""
    if mode == "exercises":
        return recommend_exercises(
            current_user=current_user,
            session=session,
            goal=goal,
            level=level,
            max_time_minutes=max_time_minutes,
            limit=limit,
        )
    if mode == "daily":
        return get_daily_fitness_advice(
            current_user=current_user,
            session=session,
            goal=goal,
            date=date,
            level=level,
            max_time_minutes=max_time_minutes,
        )
    raise ToolError("mode 只能是 exercises 或 daily")


def set_fitness_scene(
    *,
    current_user: User,
    session: Session,
    scene: str,
) -> dict[str, Any]:
    """记住用户选择的运动场景（居家健身 / 健身房健身）。"""
    try:
        normalized = normalize_scene(scene)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    if normalized is None:
        raise ToolError("健身场景只能是 home（居家健身）或 gym（健身房健身）")
    current_user.fitness_scene = normalized
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    label = EXERCISE_SCENE_LABELS[normalized]
    return {
        "scene": normalized,
        "scene_label": label,
        "message": f"已记住你的健身场景：{label}。之后只推荐这个场景的运动；想换随时告诉我。",
    }


def get_fitness_profile(
    *,
    current_user: User,
    session: Session,
) -> dict[str, Any]:
    """读当前用户的健身档案、选中的多个健身目标和营养目标。"""
    profile = fitness_service.profile_dict(current_user)
    targets = fitness_service.targets_for_user(current_user)
    if profile is None:
        return {
            "profile": None,
            "targets": None,
            "direction": fitness_service.profile_direction(current_user),
            "fitness_goals": fitness_service.selected_fitness_goals(current_user),
            "message": "还没填全身体档案，暂时算不出热量；方向以 direction 为准，健身模式可先不选子目标。",
        }
    return {"profile": profile, "targets": targets}


def _local_day(value: datetime) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    return value.astimezone().date()


def _meal_dict(log: MealLog) -> dict[str, Any]:
    return {
        "id": log.id,
        "recipe_id": log.recipe_id,
        "dish_name": log.dish_name,
        "source": log.source,
        "meal_type": log.meal_type,
        "servings": log.servings,
        "eaten_at": log.eaten_at.isoformat() if log.eaten_at else None,
        "calories_kcal": log.calories_kcal,
        "protein_g": log.protein_g,
        "carbs_g": getattr(log, "carbs_g", 0.0) or 0.0,
        "fat_g": getattr(log, "fat_g", 0.0) or 0.0,
        "fiber_g": getattr(log, "fiber_g", 0.0) or 0.0,
        "added_sugar_g": getattr(log, "added_sugar_g", 0.0) or 0.0,
        "sodium_mg": getattr(log, "sodium_mg", None),
        "gi_value": getattr(log, "gi_value", None),
        "purine_level": getattr(log, "purine_level", None),
        "food_groups": getattr(log, "food_groups", None) or [],
        "risk_flags": getattr(log, "risk_flags", None) or [],
    }


def _daily_progress_data(
    current_user: User, session: Session, target_day: date
) -> dict[str, Any]:
    from app.services.diet_stats import build_progress

    progress = build_progress(session, current_user, target_day)
    targets = fitness_service.targets_for_user(current_user)
    result: dict[str, Any] = {
        "date": progress["date"].isoformat(),
        "calories": progress["calories"],
        "protein_g": progress["protein_g"],
        "carbs_g": progress["carbs_g"],
        "fat_g": progress["fat_g"],
        "fiber_g": progress["fiber_g"],
        "meal_count": progress["meal_count"],
        "meals": [_meal_dict(log) for log in progress["meals"]],
        "balance": progress["balance"],
        "warnings": progress["warnings"],
        "burned_kcal": progress["burned_kcal"],
        "day_type": progress.get("day_type"),
        "day_type_label": progress.get("day_type_label"),
    }
    if targets is None:
        result["message"] = (
            "健身档案还没填完整，算不出每日热量和蛋白质目标；"
            "请先到「健身档案」页补全身高、体重和活动量。"
        )
    return result


def log_meal(
    *,
    current_user: User,
    session: Session,
    recipe_id: int | None = None,
    meal_type: str = "lunch",
    servings: float = 1,
    dish_name: str | None = None,
    eaten_at: str | datetime | None = None,
    calories_kcal: int | None = None,
    protein_g: float | None = None,
    weight_g: float | None = None,
    carbs_g: float | None = None,
    fat_g: float | None = None,
    fiber_g: float | None = None,
    added_sugar_g: float | None = None,
    sodium_mg: float | None = None,
    gi_value: int | None = None,
    purine_level: str | None = None,
    food_groups: list[str] | None = None,
    image_url: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    """记一餐：统一走 HTTP 入口同一套估算、风险校验与入库逻辑。"""
    try:
        payload = MealLogCreate.model_validate(
            {
                "recipe_id": recipe_id,
                "dish_name": dish_name,
                "meal_type": meal_type,
                "servings": servings,
                "eaten_at": eaten_at,
                "calories_kcal": calories_kcal,
                "protein_g": protein_g,
                "weight_g": weight_g,
                "carbs_g": carbs_g,
                "fat_g": fat_g,
                "fiber_g": fiber_g,
                "added_sugar_g": added_sugar_g,
                "sodium_mg": sodium_mg,
                "gi_value": gi_value,
                "purine_level": purine_level,
                "food_groups": food_groups,
                "image_url": image_url,
                "source": source,
            }
        )
    except ValidationError as exc:
        raise ToolError(f"记餐参数不对：{exc.errors()[0].get('msg', '参数错误')}") from exc
    from fastapi import HTTPException

    from app.routers.fitness import log_meal as create_meal

    try:
        log = create_meal(payload, current_user=current_user, session=session)
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc
    result = _meal_dict(log)
    result["progress"] = _daily_progress_data(current_user, session, _local_day(log.eaten_at))
    result["message"] = f"已记录这一餐：{log.dish_name}（{log.servings:g} 份）。"
    return result


def get_daily_progress(
    *,
    current_user: User,
    session: Session,
    date: str | None = None,
) -> dict[str, Any]:
    """读某天（默认今天）的饮食记录、已摄入、目标和剩余。"""
    if date:
        try:
            target_day = dt.date.fromisoformat(date)
        except ValueError as exc:
            raise ToolError("date 要写成 YYYY-MM-DD") from exc
    else:
        target_day = datetime.now().astimezone().date()
    return _daily_progress_data(current_user, session, target_day)


def log_weight(
    *,
    current_user: User,
    session: Session,
    weight_kg: float,
) -> dict[str, Any]:
    """记录一次体重，返回体重、与上次的变化和距目标。"""
    try:
        weight = float(weight_kg)
    except (TypeError, ValueError) as exc:
        raise ToolError("体重 weight_kg 必须是数字") from exc
    if not 25 <= weight <= 300:
        raise ToolError("体重应在 25 到 300 kg 之间")
    previous = session.exec(
        select(WeightLog)
        .where(WeightLog.user_id == current_user.id)
        .order_by(desc(col(WeightLog.recorded_at)), desc(col(WeightLog.id)))
    ).first()
    log = WeightLog(
        user_id=current_user.id or 0,
        weight_kg=round(weight, 2),
        recorded_at=utcnow(),
    )
    session.add(log)
    session.commit()
    session.refresh(log)
    result: dict[str, Any] = {
        "id": log.id,
        "weight_kg": log.weight_kg,
        "recorded_at": log.recorded_at.isoformat(),
        "message": f"已记录体重 {log.weight_kg:g} kg。",
    }
    if previous is not None:
        result["previous_weight_kg"] = previous.weight_kg
        result["change_kg"] = round(log.weight_kg - previous.weight_kg, 2)
    if current_user.target_weight_kg is not None:
        result["target_weight_kg"] = current_user.target_weight_kg
        result["distance_to_target_kg"] = round(
            abs(log.weight_kg - current_user.target_weight_kg), 2
        )
    return result


def set_fitness_goals(
    *,
    current_user: User,
    session: Session,
    fitness_goals: list[str],
    primary_goal: str | None = None,
) -> dict[str, Any]:
    """设置健身方向和多选目标；fitness_goals=[] 表示普通模式，主目标为 maintain。"""
    try:
        targets = fitness_service.apply_goal_choice(
            current_user, fitness_goals, primary_goal
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return {
        "profile": fitness_service.profile_dict(current_user),
        "targets": targets,
        "message": "已保存健身方向与目标。" if targets else "目标已保存；还需补全身体数据才能计算每日热量。",
    }


def set_health_mode(
    *,
    current_user: User,
    session: Session,
    mode: str,
) -> dict[str, Any]:
    """切换普通 / 医疗健康模式。健身模式请用 set_fitness_goals 带上目标。"""
    if mode not in ("healthy", "medical"):
        raise ToolError("mode 只能是 healthy 或 medical；健身请用 set_fitness_goals 并选目标")
    try:
        targets = fitness_service.apply_profile_direction(current_user, mode)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    if mode == "medical":
        message = "已切换到医疗健康模式。这里只做饮食与健康信息参考，不诊断、不开药，不能替代医生。"
    else:
        message = "已切换到普通模式。"
    return {
        "profile": fitness_service.profile_dict(current_user),
        "targets": targets,
        "message": message,
    }


def query_nutrition(
    *,
    current_user: User,
    session: Session,
    food_name: str,
    weight_g: float = 100,
) -> dict[str, Any]:
    """查本地食物营养库（每 100g 与按克数折算），用于营养数值问答与记录前估算。"""
    del current_user
    from app.services.food_nutrition import lookup_nutrition

    if not str(food_name or "").strip():
        raise ToolError("food_name 不能为空，例如：鸡胸肉")
    try:
        grams = float(weight_g)
    except (TypeError, ValueError) as exc:
        raise ToolError("weight_g 必须是数字（克）") from exc
    if not 1 <= grams <= 5000:
        raise ToolError("weight_g 应在 1 到 5000 克之间")
    result = lookup_nutrition(session, str(food_name), grams)
    if result.get("found"):
        result["message"] = (
            f"已按 {grams:g} 克折算；宏量/纤维/钠来自本地食物营养库（USDA FDC 匹配或代理，未匹配为本地估算），"
            "GI、嘌呤、添加糖一律是本地估算、没有权威逐项来源，不是精确值或医学结论。"
        )
        result["evidence_disclaimer"] = (
            "引用数字时请一并说明：宏量可能来自 USDA FDC 匹配/代理；GI/嘌呤/添加糖为本地估算，仅供参考。"
        )
    return result


def lookup_nutrition(
    *,
    current_user: User,
    session: Session,
    query: str,
    weight_g: float = 100,
    max_results: int = 5,
) -> dict[str, Any]:
    """食物营养统一入口：先查本地库，没有命中再查 USDA FoodData Central。"""
    name = str(query or "").strip()
    if not name:
        raise ToolError("query 不能为空，例如：鸡胸肉")
    local = query_nutrition(
        current_user=current_user,
        session=session,
        food_name=name,
        weight_g=weight_g,
    )
    if local.get("found"):
        local["source"] = "local"
        return local
    try:
        usda = food_data_service.search_food_data(name, max_results=max_results)
    except food_data_service.FoodDataError as exc:
        raise ToolError(f"本地营养库没有命中，公开营养数据库查询也失败：{exc}") from exc
    if not isinstance(usda, dict):
        usda = {"results": []}
    result = dict(usda)
    result["source"] = "usda_fdc"
    result["local_found"] = False
    if not result.get("results"):
        result["message"] = (
            "本地营养库和 USDA FoodData Central 都没有命中；可以换英文食物名，"
            "或改用 web_lookup 查公开资料。"
        )
    return result


def get_monthly_report(
    *,
    current_user: User,
    session: Session,
    month: str | None = None,
) -> dict[str, Any]:
    """自然语言月度统计：热量与三大营养素日均、记录天数、达标与建议。"""
    from app.services.diet_stats import build_monthly_report

    try:
        report = build_monthly_report(session, current_user, month=month)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return {
        key: report[key]
        for key in (
            "month", "start_date", "end_date", "recorded_days", "elapsed_days", "data_sufficient",
            "meal_count", "totals", "daily_average", "targets", "top_dish", "suggestions", "disclaimer",
        )
    }


def get_weekly_report(
    *,
    current_user: User,
    session: Session,
    date: str | None = None,
) -> dict[str, Any]:
    """周报 / 周趋势：最近 7 天平均热量、蛋白、碳水和脂肪、体重、记录天数与建议。"""
    from app.services.weekly_report import build_weekly_report

    end = None
    if date:
        try:
            end = dt.date.fromisoformat(date)
        except ValueError as exc:
            raise ToolError("date 要写成 YYYY-MM-DD") from exc
    report = build_weekly_report(session, current_user, end_day=end)
    return report


def get_health_report(
    *,
    current_user: User,
    session: Session,
    period: str = "day",
    date: str | None = None,
    month: str | None = None,
) -> dict[str, Any]:
    """饮食记录报告统一入口：period=day / week / month。"""
    if period == "day":
        result = get_daily_progress(
            current_user=current_user,
            session=session,
            date=date,
        )
    elif period == "week":
        result = get_weekly_report(
            current_user=current_user,
            session=session,
            date=date,
        )
    elif period == "month":
        result = get_monthly_report(
            current_user=current_user,
            session=session,
            month=month,
        )
    else:
        raise ToolError("period 只能是 day、week 或 month")
    result["period"] = period
    return result


def set_chronic_tags(
    *,
    current_user: User,
    session: Session,
    tags: list[str],
) -> dict[str, Any]:
    """设置 / 清空慢病标签（type2_diabetes、hypertension、gout、hyperlipidemia，也接受中文）。"""
    from app.services.medical_rules import (
        MEDICAL_DISCLAIMER,
        chronic_labels,
        day_limits,
        normalize_chronic_tags,
    )

    try:
        normalized = normalize_chronic_tags(tags)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    current_user.chronic_tags = normalized
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return {
        "chronic_tags": normalized,
        "labels": chronic_labels(normalized),
        "limits": day_limits(current_user),
        "message": "已保存慢病标签；之后记录饮食和推荐时会按对应通用规则提醒。" if normalized else "已清空慢病标签。",
        "disclaimer": MEDICAL_DISCLAIMER,
    }


def get_health_rules(
    *,
    current_user: User,
    session: Session,
) -> dict[str, Any]:
    """读取慢病规则、上限、进餐顺序建议，以及该用户的食材红榜 / 黑榜。"""
    from app.services.medical_rules import (
        CHRONIC_TAGS,
        MEDICAL_DISCLAIMER,
        build_red_black_lists,
        chronic_labels,
        day_limits,
        meal_order_advice,
    )

    tags = [tag for tag in (current_user.chronic_tags or []) if tag in CHRONIC_TAGS]
    return {
        "chronic_tags": tags,
        "labels": chronic_labels(tags),
        "medical_notes": (current_user.medical_notes or "").strip(),
        "limits": day_limits(current_user),
        "meal_order_advice": meal_order_advice(current_user),
        "red_black_lists": build_red_black_lists(session, current_user),
        "message": "没有慢病标签时，请先在档案里选择，或告诉我具体标签（2型糖尿病 / 高血压 / 痛风 / 高血脂）。"
        if not tags else "已按你的慢病标签读取通用规则与红黑榜；仅作饮食参考，不替代医生。",
        "disclaimer": MEDICAL_DISCLAIMER,
    }


def get_risk_review(
    *,
    current_user: User,
    session: Session,
    date: str | None = None,
) -> dict[str, Any]:
    """周度慢病风险复盘：高盐 / 高糖 / 高嘌呤 / 高脂超限天数与建议。"""
    from app.services.medical_rules import build_risk_review

    end = None
    if date:
        try:
            end = dt.date.fromisoformat(date)
        except ValueError as exc:
            raise ToolError("date 要写成 YYYY-MM-DD") from exc
    return build_risk_review(session, current_user, end_day=end)


def health_rules(
    *,
    current_user: User,
    session: Session,
    action: str = "rules",
    tags: list[str] | None = None,
    date: str | None = None,
) -> dict[str, Any]:
    """慢病规则统一入口：action=rules / risk / set_tags。"""
    if action == "rules":
        return get_health_rules(current_user=current_user, session=session)
    if action == "risk":
        return get_risk_review(
            current_user=current_user,
            session=session,
            date=date,
        )
    if action == "set_tags":
        if tags is None:
            raise ToolError("设置慢病标签时 tags 必填；清空标签传 []")
        return set_chronic_tags(
            current_user=current_user,
            session=session,
            tags=tags,
        )
    raise ToolError("action 只能是 rules、risk 或 set_tags")


def get_day_targets(
    *,
    current_user: User,
    session: Session,
    day_type: str = "rest",
) -> dict[str, Any]:
    """健身训练日 / 休息日两套摄入标准（热量、蛋白质、碳水、脂肪）。"""
    del session
    try:
        targets = fitness_service.targets_for_day_type(current_user, day_type)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    if targets is None:
        raise ToolError("先完善身体档案（性别、年龄、身高、体重、活动量），才能算训练日 / 休息日食谱。")
    return {
        "day_type": targets.get("day_type"),
        "day_type_label": targets.get("day_type_label"),
        "targets": targets,
        "message": f"{targets.get('day_type_label', day_type)}：热量 {targets['calorie_target_kcal']} kcal，蛋白质 {targets['protein_target_g']} g。",
    }


def log_exercise(
    *,
    current_user: User,
    session: Session,
    exercise_name: str,
    duration_minutes: float = 0,
    intensity: str = "medium",
    calories_burned: float | None = None,
) -> dict[str, Any]:
    """记录一次运动消耗，当日热量与蛋白质额度会自动上调（估算）。"""
    from app.models import ExerciseLog
    from app.services.diet_stats import local_day

    name = str(exercise_name or "").strip()
    if not name:
        raise ToolError("请填写运动名称，例如：快走、跑步、力量训练")
    if intensity not in {"low", "medium", "high"}:
        raise ToolError("intensity 只能是 low / medium / high")
    try:
        minutes_input = float(duration_minutes or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError("duration_minutes 必须是数字（分钟）") from exc
    if not (0 <= minutes_input <= 1440):
        raise ToolError("运动时长需要在 0 到 1440 分钟之间")
    if calories_burned is None:
        minutes = minutes_input
        if minutes <= 0:
            raise ToolError("需要提供运动时长（分钟）或 calories_burned")
        met = {"low": 2.8, "medium": 4.5, "high": 7.0}[intensity]
        weight = float(current_user.weight_kg or 60)
        burned = round(met * 3.5 * weight / 200.0 * minutes, 1)
    else:
        try:
            burned_value = float(calories_burned)
        except (TypeError, ValueError) as exc:
            raise ToolError("calories_burned 必须是数字") from exc
        if not (0 <= burned_value <= 2500):
            raise ToolError("calories_burned 需要在 0 到 2500 kcal 之间；异常数值不能记入")
        burned = round(burned_value, 1)
    row = ExerciseLog(
        user_id=current_user.id or 0,
        exercise_name=name,
        duration_minutes=round(float(duration_minutes or 0), 1),
        intensity=intensity,
        calories_burned=burned,
        logged_at=utcnow(),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    today = local_day(row.logged_at)
    return {
        "id": row.id,
        "exercise_name": row.exercise_name,
        "duration_minutes": row.duration_minutes,
        "intensity": row.intensity,
        "calories_burned": row.calories_burned,
        "logged_at": row.logged_at.isoformat(),
        "progress": _daily_progress_data(current_user, session, today),
        "message": f"已记录运动消耗 {burned:g} kcal；今日热量与蛋白质额度已上调（蛋白质按每 100 kcal 约 3 g 估算）。",
    }


def replace_recipe_ingredient(
    *,
    current_user: User,
    session: Session,
    recipe_id: int,
    ingredient: str,
    replacement: str | None = None,
) -> dict[str, Any]:
    """菜谱食材替换：换成同营养量级的同类食材并重算每份营养（预览，不直接保存）。"""
    from app.services.recipe_replace import RecipeReplaceError, replace_ingredient_preview

    recipe = session.get(Recipe, recipe_id)
    if recipe is None or (recipe.owner_id is not None and recipe.owner_id != current_user.id):
        raise ToolError("菜谱不存在，或者不属于你")
    context = build_nutrition_context(current_user)
    try:
        result = replace_ingredient_preview(
            session, recipe, ingredient, replacement, exclude_terms=context.avoid_terms,
            user=current_user,
        )
    except RecipeReplaceError as exc:
        raise ToolError(str(exc)) from exc
    result["message"] = (
        f"可以把「{result['replaced']}」换成「{result['replacement']}」（约 {result['grams_after']:g} 克）；"
        f"每份热量变化 {result['calorie_change_pct']}%，每份 {result['new_per_serving']['calories_kcal']} kcal。"
    )
    return result


_REFERENCE_PROFILE_DEFAULTS: dict[str, Any] = {
    "sex": "male",
    "age": 22,
    "height_cm": 180.0,
    "weight_kg": 130.0,
    "activity_level": "moderate",
    "goal": "maintain",
}
_REFERENCE_PROFILE_RANGE = "21–22 岁男性、身高 175–185 cm、体重 120–140 kg"


def _meal_plan_planning_user(user: User) -> tuple[User, bool]:
    """档案不完整时补一份参考画像用于本次规划，不改写用户真实档案。"""
    if fitness_service.targets_for_user(user) is not None:
        return user, False
    defaults = getattr(fitness_service, "DEFAULT_PROFILE", None) or _REFERENCE_PROFILE_DEFAULTS
    updates = {
        key: value
        for key, value in defaults.items()
        if getattr(user, key, None) is None
    }
    return user.model_copy(update=updates), True


def build_meal_plan(
    *,
    current_user: User,
    session: Session,
    scope: str = "day",
    meal_type: str | None = None,
    day_type: str | None = None,
    start: str | None = None,
    preferences: list[str] | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """生成单日 / 单餐 / 周度食谱（训练日或休息日标准；收藏优先）。

    start 仅对 scope=week 生效：today / next_week / this_week / tomorrow。
    档案不完整时按参考画像生成并显式标记 reference_profile，不编造用户数据。
    """
    from app.services.fitness_plan import (
        FitnessPlanError,
        build_fitness_meal_plan,
        build_weekly_meal_plan,
        resolve_plan_start,
    )
    from app.services.weekly_menu import build_weekly_menu

    planning_user, used_reference = _meal_plan_planning_user(current_user)
    default_checker = getattr(fitness_service, "is_default_profile", None)
    is_default = bool(callable(default_checker) and default_checker(current_user))
    reference_mode = used_reference or is_default
    try:
        if scope == "week":
            start_date = resolve_plan_start(start)
            if fitness_service.profile_direction(current_user) == "fitness":
                result = build_weekly_meal_plan(
                    session,
                    planning_user,
                    day_type=day_type,
                    start_date=start_date,
                )
            else:
                try:
                    result = build_weekly_menu(
                        session,
                        planning_user,
                        day_type=day_type,
                        start_date=start_date,
                        reference_mode=reference_mode,
                        preferences=preferences,
                        seed=seed,
                    )
                except FitnessPlanError as variety_error:
                    try:
                        result = build_weekly_meal_plan(
                            session,
                            planning_user,
                            day_type=day_type,
                            start_date=start_date,
                        )
                        result["planner"] = "strict_fallback"
                    except FitnessPlanError as strict_error:
                        raise ToolError(str(variety_error)) from strict_error
        else:
            result = build_fitness_meal_plan(
                session, planning_user, scope=scope, meal_type=meal_type, day_type=day_type
            )
    except FitnessPlanError as exc:
        raise ToolError(str(exc)) from exc
    if reference_mode:
        reference_range = getattr(
            fitness_service, "DEFAULT_PROFILE_RANGE", _REFERENCE_PROFILE_RANGE
        )
        result["reference_profile"] = True
        result["reference_profile_note"] = (
            f"当前餐单按系统参考画像（{reference_range} 的中值）估算，不是你的真实身体数据；"
            "到「健身档案」改成自己的数据后重新生成，会更贴合你。"
        )
    return result


def remember_user_fact(
    *,
    current_user: User,
    session: Session,
    fact: str,
    kind: str = "fact",
) -> dict[str, Any]:
    """把用户明确说出的稳定事实 / 偏好 / 目标存为跨会话长期记忆。"""
    try:
        item, created = user_memory_service.add_user_memory(
            session,
            current_user.id or 0,
            fact,
            kind=kind,
            source="assistant",
        )
    except user_memory_service.MemoryError as exc:
        raise ToolError(str(exc)) from exc
    return {
        "ok": True,
        "id": item.id,
        "kind": item.kind,
        "content": item.content,
        "created": created,
        "note": "已存入长期记忆；用户可在设置里查看、修改或删除。",
    }


def forget_user_memory(
    *,
    current_user: User,
    session: Session,
    memory_id: int,
) -> dict[str, Any]:
    """删除一条长期记忆（用户要求忘掉或纠正时用）。"""
    if not user_memory_service.delete_user_memory(session, current_user.id or 0, memory_id):
        raise ToolError("没找到这条记忆，可能已经删除了。")
    return {"ok": True, "id": memory_id}


def manage_memory(
    *,
    current_user: User,
    session: Session,
    action: str = "remember",
    fact: str | None = None,
    kind: str = "fact",
    memory_id: int | None = None,
) -> dict[str, Any]:
    """长期记忆统一入口：action=remember / forget。"""
    if action == "remember":
        if not str(fact or "").strip():
            raise ToolError("记住事实时 fact 必填")
        return remember_user_fact(
            current_user=current_user,
            session=session,
            fact=str(fact),
            kind=kind,
        )
    if action == "forget":
        if memory_id is None:
            raise ToolError("删除记忆时 memory_id 必填")
        return forget_user_memory(
            current_user=current_user,
            session=session,
            memory_id=memory_id,
        )
    raise ToolError("action 只能是 remember 或 forget")


TOOL_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "recommend_recipes": recommend_recipes,
    "get_recipe": get_recipe,
    "generate_recipe": generate_recipe,
    "save_custom_recipe": save_custom_recipe,
    "list_my_recipes": list_my_recipes,
    "add_shopping_items": add_shopping_items,
    "create_reminder": create_reminder,
    "search_food_data": search_food_data,
    "web_search": web_search,
    "fetch_webpage": fetch_webpage,
    "recommend_exercises": recommend_exercises,
    "get_daily_fitness_advice": get_daily_fitness_advice,
    "get_fitness_profile": get_fitness_profile,
    "set_fitness_scene": set_fitness_scene,
    "log_meal": log_meal,
    "get_daily_progress": get_daily_progress,
    "log_weight": log_weight,
    "set_fitness_goals": set_fitness_goals,
    "set_health_mode": set_health_mode,
    "query_nutrition": query_nutrition,
    "get_monthly_report": get_monthly_report,
    "get_weekly_report": get_weekly_report,
    "set_chronic_tags": set_chronic_tags,
    "get_health_rules": get_health_rules,
    "get_risk_review": get_risk_review,
    "get_day_targets": get_day_targets,
    "log_exercise": log_exercise,
    "replace_recipe_ingredient": replace_recipe_ingredient,
    "build_meal_plan": build_meal_plan,
    "remember_user_fact": remember_user_fact,
    "forget_user_memory": forget_user_memory,
    "get_health_report": get_health_report,
    "lookup_nutrition": lookup_nutrition,
    "web_lookup": web_lookup,
    "get_fitness_advice": get_fitness_advice,
    "health_rules": health_rules,
    "manage_memory": manage_memory,
}


def execute_tool(
    name: str, arguments: Any, *, current_user: User, session: Session
) -> Any:
    """执行一个工具；永远只用 current_user，不信任模型传入的用户身份。"""
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"未知工具：{name}"}
    if name in {"remember_user_fact", "forget_user_memory", "manage_memory"} and not getattr(
        current_user, "memory_enabled", True
    ):
        return {"error": "长期记忆已被用户关闭；不能读取、写入或删除记忆。"}
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return {"error": "工具参数必须是 JSON 对象"}
    validation_error = _validate_tool_arguments(name, arguments)
    if validation_error:
        return {"error": validation_error}
    try:
        call_arguments = dict(arguments)
        if name == "save_custom_recipe":
            call_arguments["require_confirmation"] = True
        return fn(current_user=current_user, session=session, **call_arguments)
    except ToolError as exc:
        return {"error": str(exc)}
    except TypeError as exc:
        return {"error": f"工具参数不对：{exc}"}
    except Exception as exc:  # noqa: BLE001 - 工具错误要作为数据回给模型
        return {"error": f"工具执行失败：{exc}"}


def _schema_type_ok(value: Any, expected: str | list[str]) -> bool:
    if isinstance(expected, list):
        return any(_schema_type_ok(value, item) for item in expected)
    if expected == "null":
        return value is None
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _validate_tool_value(value: Any, schema: dict[str, Any], path: str) -> str | None:
    expected = schema.get("type")
    if expected and not _schema_type_ok(value, expected):
        return f"工具参数 {path} 类型不对，应为 {expected}"
    if "enum" in schema and value not in schema["enum"]:
        return f"工具参数 {path} 只能是 {schema['enum']} 之一"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return f"工具参数 {path} 不能小于 {schema['minimum']}"
        if "maximum" in schema and value > schema["maximum"]:
            return f"工具参数 {path} 不能大于 {schema['maximum']}"
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            return f"工具参数 {path} 太短"
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return f"工具参数 {path} 太长"
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            error = _validate_tool_value(item, schema["items"], f"{path}[{index}]")
            if error:
                return error
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                return f"工具参数缺少必填项 {key}"
        for key, sub_schema in schema.get("properties", {}).items():
            if key in value and isinstance(sub_schema, dict):
                error = _validate_tool_value(value[key], sub_schema, f"{path}.{key}" if path else key)
                if error:
                    return error
    return None


def _validate_tool_arguments(name: str, arguments: dict[str, Any]) -> str | None:
    spec = next((tool for tool in TOOLS if tool["function"]["name"] == name), None)
    if spec is None:
        return None
    schema = spec["function"]["parameters"]
    return _validate_tool_value(arguments, schema, "")


def _tool(
    name: str,
    description: str,
    properties: dict[str, Any] | None = None,
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


TOOLS = [
    _tool(
        "recommend_recipes",
        "按健身目标、口味和额外食材推荐菜谱。",
        {
            "limit": {"type": "integer", "description": "返回道数，默认 3"},
            "max_time_minutes": {"type": "integer", "description": "最长用时，分钟"},
            "goal": {
                "type": "string",
                "enum": ["gain_weight", "gain_muscle", "lose_weight", "lose_fat", "body_recomp", "maintain"],
            },
            "extra_ingredients": {"type": "array", "items": {"type": "string"}},
            "taste": {"type": "array", "items": {"type": "string"}},
        },
    ),
    _tool(
        "get_recipe",
        "按 id 取一道菜谱的详情（用料、步骤、营养）。",
        {"recipe_id": {"type": "integer"}},
        ["recipe_id"],
    ),
    _tool(
        "generate_recipe",
        "用户想吃某道菜或要制定新菜谱时，根据食材生成一份菜谱草稿（不写库）。返回 draft，向用户展示后问要不要保存；用户确认才调用 save_custom_recipe。",
        {
            "ingredients": {
                "type": "array",
                "items": {"type": "string"},
                "description": "主食材，如 [\"番茄\", \"牛腩\"]（至少一个非调味料食材）",
            },
            "extra_ingredients": {"type": "array", "items": {"type": "string"}},
            "goal": {
                "type": "string",
                "enum": ["gain_weight", "gain_muscle", "lose_weight", "lose_fat", "body_recomp", "maintain"],
            },
            "cuisine": {"type": "string", "description": "可选：菜系，如 家常菜/川菜"},
            "servings": {"type": "integer", "description": "几人份 1-10"},
        },
        ["ingredients"],
    ),
    _tool(
        "save_custom_recipe",
        "把 generate_recipe 的草稿保存为「我的菜谱」。必须先把草稿展示给用户并得到明确同意。第一次调用不传 confirmation_token，会返回 needs_confirmation + confirmation_token；用户确认后，带确认 token 和原样 draft 再调用才会落库。",
        {
            "draft": {"type": "object", "description": "generate_recipe 返回的 draft 对象"},
            "confirmation_token": {"type": "string", "description": "首次调用返回的确认 token；必须在用户确认后才传"},
        },
        ["draft"],
    ),
    _tool(
        "list_my_recipes",
        "列出当前用户保存的自定义菜谱（id、标题、热量、蛋白等）。用户问「我的菜谱 / 我保存的菜谱」时调用。",
        {"limit": {"type": "integer", "description": "返回数量 1-50，默认 20"}},
    ),
    _tool(
        "add_shopping_items",
        "把缺的食材加入购物清单。",
        {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "quantity": {"type": "string"},
                        "unit": {"type": "string"},
                    },
                    "required": ["name"],
                },
            }
        },
        ["items"],
    ),
    _tool(
        "create_reminder",
        "创建一条提醒（临期/做菜），remind_at 用 ISO 时间。",
        {
            "text": {"type": "string"},
            "remind_at": {"type": "string", "description": "ISO datetime，带时区更好"},
            "ingredient_id": {"type": "integer", "description": "可选，关联的食材 id"},
        },
        ["text", "remind_at"],
    ),
    _tool(
        "search_food_data",
        "查公开营养数据库 USDA FoodData Central：输入食物/菜品名，返回每 100g 能量、蛋白质、碳水、脂肪和 fdc_id/来源链接。用户问热量、营养、食材成分时优先调用；中文名无结果时换英文食物名再查；仍无结果才 web_search 兜底。",
        {
            "query": {"type": "string", "description": "食物名称，如 apple、chicken breast、番茄"},
            "max_results": {"type": "integer", "description": "返回条数 1-10，默认 5"},
        },
        ["query"],
    ),
    _tool(
        "web_search",
        "通用网页搜索兜底（最新信息/新闻/菜谱做法等）；返回标题、链接、摘要和抓取时间。营养/食材成分优先用 search_food_data，只有它无结果或需要最新网页信息时才用本工具。需要细节可再用 fetch_webpage。",
        {
            "query": {"type": "string", "description": "搜索关键词，例如：番茄炒蛋 热量"},
            "max_results": {"type": "integer", "description": "返回条数 1-10，默认 5"},
        },
        ["query"],
    ),
    _tool(
        "fetch_webpage",
        "读取一个公开网页的正文（最多约 6000 字）；只支持 http/https 公网链接，不访问内网。",
        {"url": {"type": "string", "description": "要读取的公开网页 URL"}},
        ["url"],
    ),
    _tool(
        "recommend_exercises",
        "按健身目标推荐今天练的运动。读取记忆中的 fitness_scene：未选场景时返回 plans 两套（居家健身 + 健身房健身），已选时只返回对应的一套。用户问运动/训练/今天练什么时使用；不知道目标就先问目标；必须原样展示 plans，不要漏掉任一场景或补充别的场景。",
        {
            "goal": {
                "type": "string",
                "enum": ["gain_weight", "gain_muscle", "lose_weight", "lose_fat", "body_recomp", "maintain"],
                "description": "健身目标；不填就用档案里已设的目标",
            },
            "level": {"type": "string", "enum": ["beginner", "intermediate"]},
            "max_time_minutes": {"type": "integer", "description": "这次能练多久（分钟）"},
            "limit": {"type": "integer", "description": "推荐动作数量，默认 6"},
        },
    ),
    _tool(
        "get_daily_fitness_advice",
        "今天的健身建议：是否训练日 / 恢复日、今天练什么、营养和恢复提示。读取 fitness_scene：未选返回 plans 两套，已选只返回对应一套。用户问今日 / 每日健身建议、今天怎么练时使用；必须原样展示 plans。",
        {
            "goal": {
                "type": "string",
                "enum": ["gain_weight", "gain_muscle", "lose_weight", "lose_fat", "body_recomp", "maintain"],
                "description": "健身目标；不填就用档案里的目标",
            },
            "date": {"type": "string", "description": "可选 YYYY-MM-DD，默认今天"},
            "level": {"type": "string", "enum": ["beginner", "intermediate"]},
            "max_time_minutes": {"type": "integer", "description": "今天能练多久（分钟）"},
        },
    ),
    _tool(
        "get_fitness_profile",
        "读当前用户的档案：方向（健身 / 普通 / 医疗健康）、多选健身目标、主目标、fitness_scene 运动场景记忆以及 BMR / TDEE / 热量 / 蛋白质目标。用户问每天吃多少、目标或模式设置时先调用。",
        {},
    ),
    _tool(
        "set_fitness_scene",
        "记住用户选择的运动场景：home=居家健身，gym=健身房健身。用户回复「居家健身」或「健身房健身」、明确选择或切换场景时调用；保存后马上再调用 recommend_exercises 或 get_daily_fitness_advice，按新场景重新推荐。",
        {
            "scene": {
                "type": "string",
                "enum": ["home", "gym", "居家健身", "健身房健身"],
                "description": "home=居家健身，gym=健身房健身",
            },
        },
        ["scene"],
    ),
    _tool(
        "log_meal",
        "记录用户吃的一餐（写入 meal_log）。用菜谱时传 recipe_id、meal_type 和份数，热量/蛋白按份数从菜谱计算；手工记餐传 dish_name、calories_kcal。用户说「记一下午饭的番茄炒蛋」时使用，不确定菜谱或餐次就先问。",
        {
            "recipe_id": {"type": "integer", "description": "菜谱 id；从 get_recipe / recommend_recipes 的结果里取"},
            "meal_type": {
                "type": "string",
                "enum": ["breakfast", "lunch", "dinner", "snack"],
                "description": "早餐 breakfast / 午餐 lunch / 晚餐 dinner / 加餐 snack，默认 lunch",
            },
            "servings": {"type": "number", "description": "份数，默认 1", "minimum": 0.1, "maximum": 20},
            "dish_name": {"type": "string", "description": "菜名；菜谱记餐时可省；手工记餐时必填"},
            "eaten_at": {"type": "string", "description": "可选的 ISO 日期时间，默认现在"},
            "calories_kcal": {"type": "integer", "description": "仅手工记餐：这餐热量（kcal）", "minimum": 0},
            "protein_g": {"type": "number", "description": "仅手工记餐：蛋白质（g）", "minimum": 0},
            "weight_g": {"type": "number", "description": "这一餐的重量（g，可空）", "minimum": 0, "maximum": 5000},
            "carbs_g": {"type": "number", "description": "碳水（g，可空；手工记餐可不填，会自动估算）", "minimum": 0, "maximum": 1000},
            "fat_g": {"type": "number", "description": "脂肪（g，可空）", "minimum": 0, "maximum": 1000},
            "fiber_g": {"type": "number", "description": "膳食纤维（g，可空）", "minimum": 0, "maximum": 300},
            "added_sugar_g": {"type": "number", "description": "添加糖（g，可空）", "minimum": 0, "maximum": 1000},
            "sodium_mg": {"type": "number", "description": "钠（mg，可空；来自营养标签或用户告知时必填）", "minimum": 0, "maximum": 20000},
            "gi_value": {"type": "integer", "description": "血糖生成指数 GI（0-150，可空）", "minimum": 0, "maximum": 150},
            "purine_level": {"type": "string", "enum": ["low", "medium", "high"], "description": "嘌呤等级（可空）"},
            "source": {"type": "string", "enum": ["manual", "voice", "ocr", "photo", "video", "recipe"], "description": "录入来源（可空）"},
        },
    ),
    _tool(
        "get_daily_progress",
        "读某天（默认今天）已经吃了多少、每日热量/蛋白质目标与剩余。用户问「今天还能吃多少 / 今日进度 / 已摄入多少」时必须调用。target 是 null 时说明档案不完整，要提示用户先补健身档案，不要编数字。",
        {
            "date": {"type": "string", "description": "可选 YYYY-MM-DD，默认今天"},
        },
    ),
    _tool(
        "log_weight",
        "记录一次体重（kg）到 weight_log，返回和上次的变化、距目标。用户说「体重 68.5 公斤」或让记体重时使用。",
        {
            "weight_kg": {
                "type": "number",
                "description": "体重，单位 kg，范围 25-300",
                "minimum": 25,
                "maximum": 300,
            },
        },
        ["weight_kg"],
    ),
    _tool(
        "set_fitness_goals",
        "设置当前用户的健身方向：fitness_goals 传一个或多个健身子目标；传空数组表示普通模式。primary_goal 必须是已选的子目标之一，普通模式用 maintain。",
        {
            "fitness_goals": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["gain_muscle", "gain_weight", "lose_fat", "lose_weight", "body_recomp"],
                },
                "description": "可多选：增肌 / 增重 / 减脂 / 减肥 / 塑形；普通模式传 []",
            },
            "primary_goal": {
                "type": "string",
                "enum": ["gain_muscle", "gain_weight", "lose_fat", "lose_weight", "body_recomp", "maintain"],
                "description": "用来算热量和蛋白质的主目标；必须是 fitness_goals 之一；普通模式为 maintain",
            },
        },
        ["fitness_goals"],
    ),
    _tool(
        "set_health_mode",
        "切到普通或医疗健康模式。医疗健康只做饮食和健康信息参考，不诊断、不开药、不替代医生；健身模式请用 set_fitness_goals 并带目标。",
        {
            "mode": {
                "type": "string",
                "enum": ["healthy", "medical"],
                "description": "healthy=普通，medical=医疗健康",
            },
        },
        ["mode"],
    ),
    _tool(
        "query_nutrition",
        "查本地食物营养库（每 100g 及按克数折算的热量、蛋白、碳水、脂肪、纤维、钠、GI、嘌呤）。用户问「100 克鸡胸肉有多少蛋白质」或需要营养数值时必须调用，不要把估算当精确值。",
        {
            "food_name": {"type": "string", "description": "食物或食材名，如 鸡胸肉、米饭、苹果"},
            "weight_g": {"type": "number", "description": "克数，默认 100", "minimum": 1, "maximum": 5000},
        },
        ["food_name"],
    ),
    _tool(
        "get_monthly_report",
        "自然语言月度营养统计：按月汇总热量、蛋白质、碳水、脂肪、纤维的日均值和记录天数、建议。用户问「上个月平均每天吃多少蛋白质 / 这个月怎么样」时调用。",
        {
            "month": {"type": "string", "description": "YYYY-MM，可选；默认本月"},
        },
    ),
    _tool(
        "get_weekly_report",
        "最近 7 天周报：日均热量、三大营养素、体重变化、记录天数、建议与风险复盘。用户问「这周吃得怎么样 / 本周趋势」时调用。",
        {
            "date": {"type": "string", "description": "结束日 YYYY-MM-DD，可选；默认今天"},
        },
    ),
    _tool(
        "set_chronic_tags",
        "设置 / 清空慢病标签，供慢病规则校验。tags 可传 type2_diabetes、hypertension、gout、hyperlipidemia，或中文：2型糖尿病、高血压、痛风、高血脂；清空传 []。",
        {
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "慢病标签列表，可多选；清空传 []",
            },
        },
        ["tags"],
    ),
    _tool(
        "get_health_rules",
        "读取当前用户的慢病规则：每日上限、进餐顺序建议、食材红榜 / 黑榜。用户问「糖尿病能吃什么 / 高血压怎么吃 / 痛风红黑榜」时调用。",
        {},
    ),
    _tool(
        "get_risk_review",
        "周度慢病风险复盘：最近 7 天高盐 / 高糖 / 高嘌呤 / 高脂超限天数与建议。用户问「这周有没有超标 / 控糖复盘」时调用。",
        {
            "date": {"type": "string", "description": "结束日 YYYY-MM-DD，可选"},
        },
    ),
    _tool(
        "get_day_targets",
        "读取健身训练日 / 休息日两套摄入标准（热量、蛋白质、碳水、脂肪参考）。用户问「今天训练日该吃多少 / 休息日目标」时调用。",
        {
            "day_type": {"type": "string", "enum": ["training", "rest", "normal"], "description": "训练日 / 休息日 / 普通日"},
        },
        ["day_type"],
    ),
    _tool(
        "log_exercise",
        "记录一次运动消耗；当日热量与蛋白质额度会自动上调（估算）。用户说「跑了 30 分钟 / 快走 40 分钟 / 力量训练消耗 200 千卡」时调用。",
        {
            "exercise_name": {"type": "string", "description": "运动名，如 快走、跑步、力量训练"},
            "duration_minutes": {"type": "number", "description": "时长（分钟），可空；热量明确时可为 0", "minimum": 0, "maximum": 1440},
            "intensity": {"type": "string", "enum": ["low", "medium", "high"], "description": "强度，默认 medium"},
            "calories_burned": {"type": "number", "description": "消耗热量 kcal，可空（空则按时长、强度和体重估算）", "minimum": 0, "maximum": 5000},
        },
        ["exercise_name"],
    ),
    _tool(
        "replace_recipe_ingredient",
        "菜品 / 食材替换：把菜谱里的某个食材换成同营养量级的同类食材并重算每份热量与三大营养素（仅预览）。用户说「不想吃西兰花，换成别的蔬菜」时使用。",
        {
            "recipe_id": {"type": "integer", "description": "菜谱 id"},
            "ingredient": {"type": "string", "description": "要替换的食材名，如 西兰花"},
            "replacement": {"type": "string", "description": "可选的指定替代食材；不传则从营养接近的同类中自动选"},
        },
        ["recipe_id", "ingredient"],
    ),
    _tool(
        "build_meal_plan",
        "生成食谱餐单：scope=day 单日三餐、meal 单餐、week 周度 7 天；day_type=training 训练日（热量 +150 kcal、碳水提高、带练后加餐）或 rest 休息日。用户说「帮我规划下周三餐 / 下周一日三餐 / 一周食谱 / 未来七天吃什么」时调用 scope=week，start=next_week（下周）/this_week（本周）/today（未来七天）；「今天/明天三餐」用 scope=day。用户说省钱/便宜/学生/预算时传 preferences=[\"budget\"]，快手/简单/省时传 [\"quick\"]，低卡/清淡/少油传 [\"light\"]；可叠加。「换一批/换换口味」传不同的 seed 整数（如时间戳后几位）。档案不完整时也会返回参考画像餐单并标记 reference_profile。返回菜名、餐次、热量蛋白与理由，营养为估算。",
        {
            "scope": {"type": "string", "enum": ["day", "meal", "week"], "description": "day 单日 / meal 单餐 / week 周度"},
            "meal_type": {"type": "string", "description": "scope=meal 时用：breakfast / lunch / dinner / snack / pre_workout / post_workout / regular"},
            "day_type": {"type": "string", "enum": ["training", "rest", "normal"], "description": "训练日 / 休息日 / 普通日；不传按基础目标"},
            "start": {
                "type": "string",
                "enum": ["today", "tomorrow", "this_week", "next_week"],
                "description": "scope=week 的起始日：today 今天起 / next_week 下周一 / this_week 本周一 / tomorrow 明天起",
            },
            "preferences": {
                "type": "array",
                "items": {"type": "string", "enum": ["budget", "quick", "light"]},
                "description": "预算/省时/低卡偏好：budget 省钱学生、quick 快手简单、light 低卡清淡",
            },
            "seed": {
                "type": "integer",
                "minimum": 0,
                "description": "换一批时传不同整数，让周餐单换一套菜；不传保持稳定",
            },
        },
    ),
    _tool(
        "remember_user_fact",
        "把用户明确说出的稳定事实/长期偏好/目标/习惯存入跨会话长期记忆。只在用户要求记住，或明确说出长期不变的偏好时调用；不要凭猜测保存。",
        {
            "fact": {"type": "string", "description": "要记住的稳定事实，如「不吃香菜」「每周一三五健身」「控盐」", "maxLength": 240},
            "kind": {
                "type": "string",
                "enum": ["fact", "preference", "goal", "routine"],
                "description": "fact 事实 / preference 偏好 / goal 目标 / routine 习惯",
            },
        },
        ["fact"],
    ),
    _tool(
        "forget_user_memory",
        "删除一条长期记忆。用户说「忘掉这个」「不要记得……」或要纠正记忆时调用；memory_id 来自长期记忆列表的编号。",
        {
            "memory_id": {"type": "integer", "description": "要删除的记忆编号（系统提示里的 [编号]）", "minimum": 1},
        },
        ["memory_id"],
    ),
    _tool(
        "get_health_report",
        "读取饮食记录和营养统计。period=day 读今天或某天的已摄入、目标与剩余；period=week 读最近 7 天周报；period=month 读某月月报。用户问「今天还能吃多少 / 今日进度」用 day；「这周吃得怎么样」用 week；「上个月平均 / 这个月怎样」用 month。",
        {
            "period": {
                "type": "string",
                "enum": ["day", "week", "month"],
                "description": "day 今日/某天进度；week 最近 7 天周报；month 月度报告",
            },
            "date": {"type": "string", "description": "day/week 可选 YYYY-MM-DD；week 表示结束日"},
            "month": {"type": "string", "description": "month 可选 YYYY-MM；默认本月"},
        },
        ["period"],
    ),
    _tool(
        "lookup_nutrition",
        "查食物营养的统一入口：先查本地食物营养库（每 100g 和按克数折算的热量、蛋白、碳水、脂肪、纤维、钠、GI、嘌呤），本地没有命中自动查 USDA FoodData Central（每 100g 和来源链接）。用户问食物热量、营养或食材成分时调用；不要先分别调用两个营养工具。",
        {
            "query": {"type": "string", "description": "食物或食材名，如 鸡胸肉、米饭、apple"},
            "weight_g": {"type": "number", "description": "克数，默认 100；本地命中时用于折算", "minimum": 1, "maximum": 5000},
            "max_results": {"type": "integer", "description": "USDA 返回条数 1-10，默认 5"},
        },
        ["query"],
    ),
    _tool(
        "web_lookup",
        "通用联网查询。传 query 搜索公开网页（最新信息/新闻/做法等，返回标题、链接、摘要和抓取时间）；传 url 读取公开网页正文（最多约 6000 字，只支持 http/https 公网）。query 和 url 二选一；营养/食材成分优先用 lookup_nutrition。",
        {
            "query": {"type": "string", "description": "搜索关键词，例如：番茄炒蛋 热量"},
            "url": {"type": "string", "description": "要读取的公开网页 URL"},
            "max_results": {"type": "integer", "description": "搜索结果条数 1-10，默认 5"},
        },
    ),
    _tool(
        "get_fitness_advice",
        "健身建议统一入口。mode=exercises：按目标推荐今天练的运动（未选场景返回居家/健身房两套 plans；已选只返回一套）；mode=daily：今天的健身建议（是否训练日/恢复日、训练、营养、恢复提示）。只使用工具返回的动作和组次，按 plans 原样展示并遵守场景选择提示。",
        {
            "mode": {
                "type": "string",
                "enum": ["exercises", "daily"],
                "description": "exercises 运动推荐；daily 今日健身建议",
            },
            "goal": {
                "type": "string",
                "enum": ["gain_weight", "gain_muscle", "lose_weight", "lose_fat", "body_recomp", "maintain"],
                "description": "健身目标；不填就用档案里已设的目标",
            },
            "date": {"type": "string", "description": "daily 可选 YYYY-MM-DD，默认今天"},
            "level": {"type": "string", "enum": ["beginner", "intermediate"]},
            "max_time_minutes": {"type": "integer", "description": "这次能练多久（分钟）"},
            "limit": {"type": "integer", "description": "exercises 动作数量，默认 6"},
        },
        ["mode"],
    ),
    _tool(
        "health_rules",
        "慢病/医疗饮食规则统一入口。action=rules：读取每日上限、进餐顺序、食材红黑榜；action=risk：最近 7 天高盐/高糖/高嘌呤/高脂风险复盘；action=set_tags：设置或清空慢病标签（tags 可传 type2_diabetes、hypertension、gout、hyperlipidemia 或中文；清空传 []）。只做通用饮食提醒，不诊断、不调整药物。",
        {
            "action": {
                "type": "string",
                "enum": ["rules", "risk", "set_tags"],
                "description": "rules 看规则；risk 风险复盘；set_tags 保存慢病标签",
            },
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "action=set_tags 时必填，可多选；清空传 []",
            },
            "date": {"type": "string", "description": "action=risk 可选结束日 YYYY-MM-DD"},
        },
        ["action"],
    ),
    _tool(
        "manage_memory",
        "长期记忆统一入口。action=remember：把用户明确说出的稳定事实/长期偏好/目标/习惯写入（fact 必填，不要凭猜测保存）；action=forget：按 memory_id 删除一条记忆（用户要求忘掉或纠正时使用）。只在用户明确要求或明确长期偏好时调用。",
        {
            "action": {
                "type": "string",
                "enum": ["remember", "forget"],
                "description": "remember 保存；forget 删除",
            },
            "fact": {"type": "string", "description": "action=remember 时必填，稳定事实", "maxLength": 240},
            "kind": {
                "type": "string",
                "enum": ["fact", "preference", "goal", "routine"],
                "description": "fact 事实 / preference 偏好 / goal 目标 / routine 习惯",
            },
            "memory_id": {"type": "integer", "description": "action=forget 时必填，记忆编号", "minimum": 1},
        },
        ["action"],
    ),
]


LEGACY_CHAT_TOOL_NAMES = frozenset({
    "get_daily_progress",
    "get_weekly_report",
    "get_monthly_report",
    "query_nutrition",
    "search_food_data",
    "web_search",
    "fetch_webpage",
    "remember_user_fact",
    "forget_user_memory",
    "recommend_exercises",
    "get_daily_fitness_advice",
    "get_health_rules",
    "get_risk_review",
    "set_chronic_tags",
})

CHAT_TOOLS = [
    tool
    for tool in TOOLS
    if tool["function"]["name"] not in LEGACY_CHAT_TOOL_NAMES
]


def tool_result_to_json(result: Any) -> str:
    """把工具结果转成喂回模型的字符串（截断过大结果）。"""
    text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) > 12000:
        text = text[:11900] + "…（已截断）"
    return text


_MEAL_PLAN_INTERNAL_FIELDS = (
    "recipe_id",
    "recipe_servings",
    "calories_per_serving_kcal",
    "protein_per_serving_g",
    "carbs_per_serving_g",
    "fat_per_serving_g",
)
_MEAL_PLAN_MODEL_NOTE = (
    "回复时每餐只介绍一道菜，按一人一餐的参考份量来写；不要出现菜谱 id、几人份、份数、"
    "倍数或每份换算，热量和蛋白质用该餐合计值；不要额外再建议加一整道菜。"
)


def _meal_plan_for_model_entry(meal: Any) -> Any:
    if not isinstance(meal, dict):
        return meal
    return {key: value for key, value in meal.items() if key not in _MEAL_PLAN_INTERNAL_FIELDS}


def tool_result_for_model(name: str, result: Any) -> Any:
    """返回给 LLM 的工具结果视图：内部计算用的份数不进模型上下文。

    原始工具结果仍完整返回给 API/页面；这里只影响回复给用户听/看的模型输入，
    从源头避免模型把 ``recipe_servings``（如 2.4 份）误写成「2.4 人份」或「3 人份」。
    """
    if name != "build_meal_plan" or not isinstance(result, dict) or result.get("error"):
        return result
    visible = dict(result)
    if isinstance(visible.get("meals"), list):
        visible["meals"] = [_meal_plan_for_model_entry(meal) for meal in visible["meals"]]
    if isinstance(visible.get("days"), list):
        days = []
        for day in visible["days"]:
            if isinstance(day, dict) and isinstance(day.get("meals"), list):
                day = {**day, "meals": [_meal_plan_for_model_entry(meal) for meal in day["meals"]]}
            days.append(day)
        visible["days"] = days
    visible["presentation_note"] = _MEAL_PLAN_MODEL_NOTE
    return visible
