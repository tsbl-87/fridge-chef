"""Function Calling 工具层（T-19）：只操作用户自己的数据，不接受 user_id 入参。"""

from __future__ import annotations

import datetime as dt
import json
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
from app.schemas import MealLogCreate, PantryItemCreate
from app.services import fitness as fitness_service
from app.services import food_data as food_data_service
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


def get_pantry(*, current_user: User, session: Session) -> list[dict[str, Any]]:
    items = list(
        session.exec(
            select(PantryItem).where(PantryItem.user_id == current_user.id)
        ).all()
    )
    items.sort(
        key=lambda i: (
            i.expires_at is None,
            i.expires_at or date.max,
            i.id or 0,
        )
    )
    return [
        {
            "id": i.id,
            "name": i.name,
            "quantity": i.quantity,
            "unit": i.unit,
            "category": i.category,
            "expires_at": _iso(i.expires_at),
        }
        for i in items
    ]


def add_pantry_items(
    *, current_user: User, session: Session, items: list[dict[str, Any]]
) -> dict[str, Any]:
    if not isinstance(items, list) or not items:
        raise ToolError("items 不能为空")
    if len(items) > 30:
        raise ToolError("一次最多加 30 个食材")
    created: list[PantryItem] = []
    for raw in items:
        try:
            payload = PantryItemCreate.model_validate(raw)
        except ValidationError as exc:
            raise ToolError(f"食材参数不对：{exc.errors()[0].get('msg', '参数错误')}") from exc
        item = PantryItem(user_id=current_user.id or 0, **payload.model_dump())
        session.add(item)
        created.append(item)
    session.commit()
    for item in created:
        session.refresh(item)
    return {
        "count": len(created),
        "items": [
            {"id": i.id, "name": i.name, "quantity": i.quantity, "unit": i.unit}
            for i in created
        ],
    }


def remove_pantry_item(*, current_user: User, session: Session, name: str) -> dict[str, Any]:
    target = (name or "").strip()
    if not target:
        raise ToolError("要删除的食材名不能为空")
    item = session.exec(
        select(PantryItem)
        .where(PantryItem.user_id == current_user.id, PantryItem.name == target)
        .order_by(PantryItem.id)  # type: ignore[arg-type]
    ).first()
    if item is None:
        raise ToolError(f"冰箱里没有找到「{target}」")
    removed_id = item.id
    session.delete(item)
    session.commit()
    return {"removed": target, "id": removed_id}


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
    pantry_names = [
        i for i in session.exec(
            select(PantryItem.name).where(PantryItem.user_id == current_user.id)
        ).all()
    ]
    extra = [x.strip() for x in (extra_ingredients or []) if x and x.strip()]
    if not pantry_names and not extra:
        raise ToolError("冰箱里还没有食材，请先添加食材")

    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id)
            )
        ).all()
    )
    rows = _engine_recommend(
        recipes,
        pantry_names,
        limit=max(1, min(int(limit or 3), 10)),
        max_time_minutes=max_time_minutes,
        goal=goal or current_user.goal,
        extra_ingredients=extra,
        taste_prefs=taste if taste is not None else (current_user.taste_prefs or []),
        exclude_allergens=current_user.allergens or [],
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
    *, current_user: User, session: Session, draft: dict[str, Any]
) -> dict[str, Any]:
    """T-151 agent 工具：把 generate_recipe 的草稿保存为当前用户的「我的菜谱」。"""
    try:
        payload = RecipeDraft.model_validate(draft)
    except ValidationError as exc:
        raise ToolError(f"菜谱草稿校验失败：{exc.errors()[0].get('msg', '格式不对')}") from exc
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
        "meal_type": log.meal_type,
        "servings": log.servings,
        "eaten_at": log.eaten_at.isoformat() if log.eaten_at else None,
        "calories_kcal": log.calories_kcal,
        "protein_g": log.protein_g,
    }


def _daily_progress_data(
    current_user: User, session: Session, target_day: date
) -> dict[str, Any]:
    rows = list(
        session.exec(
            select(MealLog)
            .where(MealLog.user_id == current_user.id)
            .order_by(desc(col(MealLog.eaten_at)), desc(col(MealLog.id)))
        ).all()
    )
    meals = [log for log in rows if _local_day(log.eaten_at) == target_day]
    consumed = round(sum(log.calories_kcal for log in meals), 1)
    protein = round(sum(log.protein_g for log in meals), 1)
    targets = fitness_service.targets_for_user(current_user)
    calorie_target = targets["calorie_target_kcal"] if targets is not None else None
    protein_target = targets["protein_target_g"] if targets is not None else None
    result: dict[str, Any] = {
        "date": target_day.isoformat(),
        "calories": {
            "consumed": consumed,
            "target": calorie_target,
            "remaining": (
                round(calorie_target - consumed, 1)
                if calorie_target is not None
                else None
            ),
        },
        "protein_g": {
            "consumed": protein,
            "target": protein_target,
            "remaining": (
                round(protein_target - protein, 1)
                if protein_target is not None
                else None
            ),
        },
        "meal_count": len(meals),
        "meals": [_meal_dict(log) for log in meals],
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
) -> dict[str, Any]:
    """记一餐：优先用菜谱 id 和份数计算，也支持手工给菜名与热量。"""
    try:
        # 工具参数来自模型 JSON：交给 pydantic 做和 HTTP 入口一致的解析/校验。
        payload = MealLogCreate.model_validate(
            {
                "recipe_id": recipe_id,
                "dish_name": dish_name,
                "meal_type": meal_type,
                "servings": servings,
                "eaten_at": eaten_at,
                "calories_kcal": calories_kcal,
                "protein_g": protein_g,
            }
        )
    except ValidationError as exc:
        raise ToolError(f"记餐参数不对：{exc.errors()[0].get('msg', '参数错误')}") from exc

    recipe: Recipe | None = None
    if payload.recipe_id is not None:
        recipe = session.get(Recipe, payload.recipe_id)
        if recipe is None or (
            recipe.owner_id is not None and recipe.owner_id != current_user.id
        ):
            raise ToolError("菜谱不存在，或者不属于你")
        calories = (
            payload.calories_kcal
            if payload.calories_kcal is not None
            else round(recipe.calories_kcal * payload.servings)
        )
        protein = (
            payload.protein_g
            if payload.protein_g is not None
            else round(recipe.protein_g * payload.servings, 1)
        )
        name = (payload.dish_name or "").strip() or recipe.title
        source = "recipe"
    else:
        name = (payload.dish_name or "").strip()
        if not name:
            raise ToolError("请提供菜谱 recipe_id 或菜名 dish_name")
        if payload.calories_kcal is None:
            raise ToolError("手工记餐需要 calories_kcal")
        calories = payload.calories_kcal
        protein = payload.protein_g or 0.0
        source = "manual"

    eaten = payload.eaten_at if payload.eaten_at is not None else utcnow()
    if eaten.tzinfo is None:
        eaten = eaten.replace(tzinfo=datetime.now().astimezone().tzinfo)
    eaten = eaten.astimezone(dt.UTC)
    log = MealLog(
        user_id=current_user.id or 0,
        recipe_id=recipe.id if recipe is not None else None,
        dish_name=name,
        source=source,
        meal_type=payload.meal_type,
        servings=payload.servings,
        eaten_at=eaten,
        calories_kcal=int(calories),
        protein_g=float(protein),
    )
    session.add(log)
    session.commit()
    session.refresh(log)
    result = _meal_dict(log)
    result["progress"] = _daily_progress_data(current_user, session, _local_day(eaten))
    result["message"] = f"已记录这一餐：{name}（{payload.servings:g} 份）。"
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


TOOL_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "get_pantry": get_pantry,
    "add_pantry_items": add_pantry_items,
    "remove_pantry_item": remove_pantry_item,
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
}


def execute_tool(
    name: str, arguments: Any, *, current_user: User, session: Session
) -> Any:
    """执行一个工具；永远只用 current_user，不信任模型传入的用户身份。"""
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"未知工具：{name}"}
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return {"error": "工具参数必须是 JSON 对象"}
    try:
        return fn(current_user=current_user, session=session, **arguments)
    except ToolError as exc:
        return {"error": str(exc)}
    except TypeError as exc:
        return {"error": f"工具参数不对：{exc}"}
    except Exception as exc:  # noqa: BLE001 - 工具错误要作为数据回给模型
        return {"error": f"工具执行失败：{exc}"}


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


_PANTRY_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "食材名，如 鸡蛋"},
        "quantity": {"type": "number", "description": "数量，默认 1"},
        "unit": {"type": "string", "description": "单位，如 个/克/把"},
        "expires_at": {"type": "string", "description": "过期日 YYYY-MM-DD（可空）"},
        "category": {"type": "string", "description": "分类，可空"},
    },
    "required": ["name"],
}

TOOLS = [
    _tool("get_pantry", "读当前用户冰箱里的食材清单。", {}),
    _tool(
        "add_pantry_items",
        "把食材加入当前用户的冰箱（批量）。",
        {"items": {"type": "array", "items": _PANTRY_ITEM_SCHEMA}},
        ["items"],
    ),
    _tool(
        "remove_pantry_item",
        "按名字从当前用户的冰箱里删掉一条食材。",
        {"name": {"type": "string"}},
        ["name"],
    ),
    _tool(
        "recommend_recipes",
        "按用户冰箱的食材推荐菜谱（可带健身目标、口味、额外想吃的食材）。",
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
        "把 generate_recipe 的草稿保存为当前用户的「我的菜谱」。用户明确说要保存时才调用；draft 原样传入。",
        {"draft": {"type": "object", "description": "generate_recipe 返回的 draft 对象"}},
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
                "enum": ["home", "gym"],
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
]


def tool_result_to_json(result: Any) -> str:
    """把工具结果转成喂回模型的字符串（截断过大结果）。"""
    text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) > 12000:
        text = text[:11900] + "…（已截断）"
    return text
