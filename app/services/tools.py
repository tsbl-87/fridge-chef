"""Function Calling 工具层（T-19）：只操作用户自己的数据，不接受 user_id 入参。"""

from __future__ import annotations

import datetime as dt
import json
from datetime import date, datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import or_
from sqlmodel import Session, select

from app.models import (
    PantryItem,
    Recipe,
    Reminder,
    ShoppingItem,
    User,
)
from app.schemas import PantryItemCreate
from app.services import web as web_service
from app.services import fitness as fitness_service
from app.services.exercise_engine import (
    GOAL_LABELS as EXERCISE_GOAL_LABELS,
    load_exercises,
    recommend_exercises as _engine_exercise_recommend,
)
from app.services.fitness_advice import build_daily_advice
from app.services.recipe_engine import recommend_recipes as _engine_recommend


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
                or_(Recipe.owner_id.is_(None), Recipe.owner_id == current_user.id)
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
        when = when.replace(tzinfo=timezone.utc)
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
    """按健身目标推荐运动（组数次数、用时、注意事项）。"""
    chosen = goal or current_user.goal
    if not chosen:
        raise ToolError("还没有健身目标，先告诉我想增肌、减脂、塑形、增重、减肥还是保持")
    if chosen not in EXERCISE_GOAL_LABELS:
        raise ToolError("健身目标只能是增重 / 增肌 / 减肥 / 减脂 / 塑形 / 保持")
    if level not in (None, "beginner", "intermediate"):
        raise ToolError("level 只能是 beginner 或 intermediate")
    if max_time_minutes is not None and not (5 <= int(max_time_minutes) <= 180):
        raise ToolError("max_time_minutes 要在 5~180 分钟之间")
    return _engine_exercise_recommend(
        load_exercises(),
        chosen,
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
    )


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
            "message": "还没填健身档案。先在健身档案页填身体数据，或在对话里设置方向。",
        }
    return {"profile": profile, "targets": targets}


def set_fitness_goals(
    *,
    current_user: User,
    session: Session,
    fitness_goals: list[str],
    primary_goal: str | None = None,
) -> dict[str, Any]:
    """设置健身方向和多选目标；fitness_goals=[] 表示健康饮食，主目标为 maintain。"""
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
    """切换健康饮食 / 医疗健康模式。健身模式请用 set_fitness_goals 带上目标。"""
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
        message = "已切换到健康饮食模式。"
    return {
        "profile": fitness_service.profile_dict(current_user),
        "targets": targets,
        "message": message,
    }


TOOL_FUNCTIONS = {
    "get_pantry": get_pantry,
    "add_pantry_items": add_pantry_items,
    "remove_pantry_item": remove_pantry_item,
    "recommend_recipes": recommend_recipes,
    "get_recipe": get_recipe,
    "add_shopping_items": add_shopping_items,
    "create_reminder": create_reminder,
    "web_search": web_search,
    "fetch_webpage": fetch_webpage,
    "recommend_exercises": recommend_exercises,
    "get_daily_fitness_advice": get_daily_fitness_advice,
    "get_fitness_profile": get_fitness_profile,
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
        "web_search",
        "实时联网搜索最新信息（菜谱、营养、食材、新闻等）；返回标题、链接、摘要和抓取时间。需要时再用 fetch_webpage 读正文。",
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
        "按健身目标推荐今天练的运动（动作、组数次数、休息、用时、要点）。用户问运动/训练/今天练什么时使用；不知道目标就先问用户。",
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
        "今天的健身建议：是否训练日 / 恢复日、今天练什么、营养和恢复提示。用户问今日 / 每日健身建议、今天怎么练时使用。",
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
        "读当前用户的档案：方向（健身 / 健康饮食 / 医疗健康）、多选健身目标、主目标以及 BMR / TDEE / 热量 / 蛋白质目标。用户问每天吃多少、目标或模式设置时先调用。",
        {},
    ),
    _tool(
        "set_fitness_goals",
        "设置当前用户的健身方向：fitness_goals 传一个或多个健身子目标；传空数组表示健康饮食。primary_goal 必须是已选的子目标之一，健康饮食用 maintain。",
        {
            "fitness_goals": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["gain_muscle", "gain_weight", "lose_fat", "lose_weight", "body_recomp"],
                },
                "description": "可多选：增肌 / 增重 / 减脂 / 减肥 / 塑形；健康饮食传 []",
            },
            "primary_goal": {
                "type": "string",
                "enum": ["gain_muscle", "gain_weight", "lose_fat", "lose_weight", "body_recomp", "maintain"],
                "description": "用来算热量和蛋白质的主目标；必须是 fitness_goals 之一；健康饮食为 maintain",
            },
        },
        ["fitness_goals"],
    ),
    _tool(
        "set_health_mode",
        "切到健康饮食或医疗健康模式。医疗健康只做饮食和健康信息参考，不诊断、不开药、不替代医生；健身模式请用 set_fitness_goals 并带目标。",
        {
            "mode": {
                "type": "string",
                "enum": ["healthy", "medical"],
                "description": "healthy=健康饮食，medical=医疗健康",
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
