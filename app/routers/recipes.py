"""菜谱接口：list / detail / recommend（T-17）。"""

import asyncio
import base64
import binascii
import json
import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import desc, func, or_, text
from sqlmodel import Session, col, select
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import get_session
from app.deps import get_current_user, get_profile_ready_user
from app.models import CookHistory, Favorite, MealLog, Recipe, RecipeRating, User
from app.schemas import (
    CookingQuestionRequest,
    FavoriteGroupCreate,
    FavoriteToggleRequest,
    FavoriteUpdate,
    ImageRecognitionRequest,
    RecipeCustomUpdate,
    RecipeGenerateRequest,
    RecommendRequest,
)
from app.services.ai_usage import ai_quota_guard, record_ai_usage_async
from app.services.cooking_companion import answer_cooking_question, build_cooking_guide
from app.services.favorite_profile import build_favorite_profile
from app.services.fitness import GOAL_LABELS
from app.services.health_diet import MEDICAL_REDLINE, screen_health_question
from app.services.medical_rules import recipe_risk_flags
from app.services.nutrition_context import build_nutrition_context, detect_allergens
from app.services.recipe_engine import recommend_recipes
from app.services.recipe_gen import (
    CONFLICT_INGREDIENTS_ERROR,
    EMPTY_INGREDIENTS_ERROR,
    GENERATION_ERROR,
    UNREASONABLE_INGREDIENTS_ERROR,
    RecipeDraft,
    RecipeGenerationError,
    generate_recipe_draft,
    generate_recipe_draft_local,
    has_main_ingredient,
)
from app.services.recipe_helper import scale_recipe, substitution_advice
from app.services.recipe_replace import (
    RecipeReplaceError,
    replace_ingredient_preview,
    suggest_replacements,
)
from app.services.recipe_research import search_recipe_references
from app.services.vision import (
    RECOGNITION_FAILURE_MESSAGE,
    recognize_dish,
    recommend_from_image,
    stream_recipe_from_image,
)

router = APIRouter(prefix="/api/recipes", tags=["recipes"])
logger = logging.getLogger(__name__)


def _visible(recipe: Recipe, current_user: User) -> bool:
    return recipe.owner_id is None or recipe.owner_id == current_user.id


def _haystack(recipe: Recipe) -> str:
    names = " ".join(
        str(i.get("name", "")) for i in (recipe.ingredients or []) if isinstance(i, dict)
    )
    return " ".join([
        recipe.title or "",
        recipe.description or "",
        " ".join(recipe.tags or []),
        " ".join(recipe.flavor_tags or []),
        recipe.cuisine or "",
        " ".join(recipe.meal_scenes or []),
        names,
    ]).lower()


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# SQLite 的 JSON 列以 \uXXXX 转义文本存储，不能直接 CAST 后搜中文；
# 用 json_each 逐元素比较，才能把搜索从前端请求下推到数据库。
_JSON_SEARCH_SQL = text(
    """(
    EXISTS (SELECT 1 FROM json_each(recipe.tags) AS je
            WHERE lower(CAST(je.value AS TEXT)) LIKE :q ESCAPE '\\')
    OR EXISTS (SELECT 1 FROM json_each(recipe.flavor_tags) AS je
               WHERE lower(CAST(je.value AS TEXT)) LIKE :q ESCAPE '\\')
    OR EXISTS (SELECT 1 FROM json_each(recipe.meal_scenes) AS je
               WHERE lower(CAST(je.value AS TEXT)) LIKE :q ESCAPE '\\')
    OR EXISTS (SELECT 1 FROM json_each(recipe.ingredients) AS je
               WHERE lower(CAST(json_extract(je.value, '$.name') AS TEXT)) LIKE :q ESCAPE '\\')
    )"""
)

_SCENE_FILTER_SQL = text(
    """(
    EXISTS (SELECT 1 FROM json_each(recipe.meal_scenes) AS je
            WHERE CAST(je.value AS TEXT) = :scene)
    OR EXISTS (SELECT 1 FROM json_each(recipe.tags) AS je
               WHERE CAST(je.value AS TEXT) = :scene)
    )"""
)

# PostgreSQL：JSON 列是 json 类型，转 jsonb 后用 set-returning 函数展开，同样在 SQL 侧过滤 + 分页。
_PG_JSON_SEARCH_SQL = text(
    """(
    EXISTS (SELECT 1 FROM jsonb_array_elements_text(CAST(recipe.tags AS jsonb)) AS je(value)
            WHERE lower(je.value) LIKE :q ESCAPE '\\')
    OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(CAST(recipe.flavor_tags AS jsonb)) AS je(value)
               WHERE lower(je.value) LIKE :q ESCAPE '\\')
    OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(CAST(recipe.meal_scenes AS jsonb)) AS je(value)
               WHERE lower(je.value) LIKE :q ESCAPE '\\')
    OR EXISTS (SELECT 1 FROM jsonb_array_elements(CAST(recipe.ingredients AS jsonb)) AS je(value)
               WHERE lower(COALESCE(je.value ->> 'name', '')) LIKE :q ESCAPE '\\')
    )"""
)

_PG_SCENE_FILTER_SQL = text(
    """(
    EXISTS (SELECT 1 FROM jsonb_array_elements_text(CAST(recipe.meal_scenes AS jsonb)) AS je(value)
            WHERE je.value = :scene)
    OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(CAST(recipe.tags AS jsonb)) AS je(value)
               WHERE je.value = :scene)
    )"""
)


def _filter_recipes_in_python(
    recipes: list[Recipe],
    *,
    query: str | None,
    max_time: int | None,
    cuisine: str | None,
    scene: str | None,
    difficulty: str | None,
    limit: int,
    offset: int,
) -> list[Recipe]:
    """非 SQLite 方言的兼容路径；SQLite 主路径在 SQL 中完成过滤与分页。"""
    if max_time is not None:
        recipes = [r for r in recipes if r.time_minutes <= max_time]
    if query and query.strip():
        needle = query.strip().lower()
        recipes = [r for r in recipes if needle in _haystack(r)]
    if cuisine and cuisine.strip():
        wanted_cuisine = cuisine.strip()
        recipes = [r for r in recipes if wanted_cuisine in (r.cuisine or "")]
    if scene and scene.strip():
        wanted_scene = scene.strip()
        recipes = [
            r for r in recipes
            if wanted_scene in (r.meal_scenes or []) or wanted_scene in (r.tags or [])
        ]
    if difficulty and difficulty.strip():
        normalized_difficulty = {
            "简单": "easy", "较简单": "easy", "简单易做": "easy",
            "中等": "medium", "适中": "medium",
        }.get(difficulty.strip(), difficulty.strip().lower())
        recipes = [r for r in recipes if (r.difficulty or "").lower() == normalized_difficulty]
    return recipes[offset : offset + limit]


@router.get("", response_model=list[Recipe], summary="菜谱列表（内置 + 我的）")
def list_recipes(
    query: str | None = Query(default=None, max_length=50),
    max_time: int | None = Query(default=None, ge=1, le=300),
    cuisine: str | None = Query(default=None, max_length=30),
    scene: str | None = Query(default=None, max_length=30),
    difficulty: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[Recipe]:
    statement = (
        select(Recipe)
        .where(or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id))
        .order_by(col(Recipe.id))
    )
    dialect = session.get_bind().dialect.name
    if dialect not in {"sqlite", "postgresql"}:
        return _filter_recipes_in_python(
            list(session.exec(statement).all()),
            query=query,
            max_time=max_time,
            cuisine=cuisine,
            scene=scene,
            difficulty=difficulty,
            limit=limit,
            offset=offset,
        )
    json_search_sql = _PG_JSON_SEARCH_SQL if dialect == "postgresql" else _JSON_SEARCH_SQL
    scene_filter_sql = _PG_SCENE_FILTER_SQL if dialect == "postgresql" else _SCENE_FILTER_SQL

    if max_time is not None:
        statement = statement.where(Recipe.time_minutes <= max_time)
    if query and query.strip():
        pattern = f"%{_escape_like(query.strip().lower())}%"
        statement = statement.where(
            or_(
                func.lower(Recipe.title).like(pattern, escape="\\"),
                func.lower(Recipe.description).like(pattern, escape="\\"),
                func.lower(Recipe.cuisine).like(pattern, escape="\\"),
                json_search_sql.bindparams(q=pattern),
            )
        )
    if cuisine and cuisine.strip():
        cuisine_pattern = f"%{_escape_like(cuisine.strip())}%"
        statement = statement.where(col(Recipe.cuisine).like(cuisine_pattern, escape="\\"))
    if scene and scene.strip():
        statement = statement.where(scene_filter_sql.bindparams(scene=scene.strip()))
    if difficulty and difficulty.strip():
        normalized_difficulty = {
            "简单": "easy", "较简单": "easy", "简单易做": "easy",
            "中等": "medium", "适中": "medium",
        }.get(difficulty.strip(), difficulty.strip().lower())
        statement = statement.where(
            func.lower(Recipe.difficulty) == normalized_difficulty
        )
    statement = statement.offset(offset).limit(limit)
    return list(session.exec(statement).all())


@router.get("/filters", summary="菜谱筛选可选值")
def recipe_filter_options(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id)
            )
        ).all()
    )
    cuisines = sorted({r.cuisine for r in recipes if r.cuisine})
    scenes: list[str] = []
    for recipe in recipes:
        for scene in recipe.meal_scenes or []:
            if scene not in scenes:
                scenes.append(scene)
    return {
        "cuisines": cuisines,
        "meal_scenes": scenes,
        "difficulties": [
            {"value": "easy", "label": "简单"},
            {"value": "medium", "label": "中等"},
        ],
    }


def _decode_recognition_image(payload: ImageRecognitionRequest) -> tuple[bytes, str]:
    mime_type = payload.mime_type.strip().lower()
    if mime_type not in {"image/jpeg", "image/jpg", "image/png", "image/webp"}:
        raise HTTPException(status_code=415, detail="只支持 JPG、PNG 或 WebP 图片。")
    raw = payload.image_base64.strip()
    if raw.startswith("data:"):
        if "," not in raw:
            raise HTTPException(status_code=400, detail="图片数据格式不对，请重新选择图片。")
        raw = raw.split(",", 1)[1]
    try:
        image_bytes = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="图片数据格式不对，请重新选择图片。") from exc
    if not image_bytes or len(image_bytes) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="图片不能超过 8 MB。")
    return image_bytes, mime_type


@router.post("/recognize", summary="用户主动发图后识别菜品 / 食材，并给出收藏优先的推荐")
@ai_quota_guard
async def recognize_recipe_image(
    payload: ImageRecognitionRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    user_id = current_user.id or 0
    image_bytes, mime_type = _decode_recognition_image(payload)
    from app.routers.vision import _sanitize_image

    image_bytes, mime_type = await run_in_threadpool(_sanitize_image, image_bytes, mime_type)

    usages: list[tuple[str, dict | None]] = []

    def _collect_usage(model: str, usage: dict | None) -> None:
        usages.append((model, usage))

    try:
        recognition = await recognize_dish(image_bytes, mime_type, on_usage=_collect_usage)
    finally:
        for model, usage in usages:
            await record_ai_usage_async(
                session.get_bind(),
                user_id=user_id,
                operation="vision",
                model=model,
                usage=usage,
            )
    if recognition is None:
        from app.services.vision import consume_vision_error

        if consume_vision_error("recognize"):
            raise HTTPException(status_code=502, detail="视觉识别服务暂时不可用，请稍后重试或直接输入食材。")
        return {
            "recognized": False,
            "message": RECOGNITION_FAILURE_MESSAGE,
            "recommendations": [],
        }
    return recommend_from_image(
        session, current_user, recognition, limit=payload.limit
    )


@router.post("/recognize/stream", summary="图片识别并流式输出完整家常做法")
@ai_quota_guard
async def recognize_recipe_image_stream(
    payload: ImageRecognitionRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> StreamingResponse:
    user_id = current_user.id or 0
    image_bytes, mime_type = _decode_recognition_image(payload)
    from app.routers.vision import _sanitize_image

    image_bytes, mime_type = await run_in_threadpool(_sanitize_image, image_bytes, mime_type)
    usages: list[tuple[str, dict | None]] = []

    def _collect_usage(model: str, usage: dict | None) -> None:
        usages.append((model, usage))

    async def _events():
        answer_parts: list[str] = []
        recognition = None
        error_sent = False
        try:
            async for event in stream_recipe_from_image(image_bytes, mime_type, on_usage=_collect_usage):
                if event.get("type") == "delta":
                    text = str(event.get("text") or "")
                    if not text:
                        continue
                    answer_parts.append(text)
                    yield "data: " + json.dumps({"type": "delta", "text": text}, ensure_ascii=False) + "\n\n"
                elif event.get("type") == "done":
                    recognition = event.get("recognition")
                elif event.get("type") == "error":
                    error_sent = True
                    yield "data: " + json.dumps(
                        {"type": "error", "message": event.get("message") or "图片识别失败，请稍后再试。"},
                        ensure_ascii=False,
                    ) + "\n\n"
            if error_sent:
                return
            if recognition is None:
                yield "data: " + json.dumps(
                    {"type": "error", "message": "没能准确识别出照片里的食材或菜品，请重试。"},
                    ensure_ascii=False,
                ) + "\n\n"
                return
            answer_text = "".join(answer_parts).strip()
            data = recommend_from_image(
                session,
                current_user,
                recognition,
                limit=payload.limit,
                answer_text=answer_text or None,
            )
            yield "data: " + json.dumps({"type": "final", "data": data}, ensure_ascii=False) + "\n\n"
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 流式回答中的异常通过 SSE 告知前端
            logger.exception("流式图片识别失败")
            yield "data: " + json.dumps(
                {"type": "error", "message": "图片识别失败，请稍后再试。"},
                ensure_ascii=False,
            ) + "\n\n"
        finally:
            for model, usage in usages:
                try:
                    await record_ai_usage_async(
                        session.get_bind(),
                        user_id=user_id,
                        operation="vision",
                        model=model,
                        usage=usage,
                    )
                except Exception:  # noqa: BLE001 - 用量记录失败不影响已返回的回答
                    logger.exception("记录流式视觉用量失败")

    return StreamingResponse(
        _events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/recommend", summary="按食材 + 目标 + 口味推荐")
def recommend(
    payload: RecommendRequest,
    current_user: User = Depends(get_profile_ready_user),
    session: Session = Depends(get_session),
) -> dict:
    extra = [name.strip() for name in payload.extra_ingredients if name and name.strip()]

    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id)
            )
        ).all()
    )
    goal = payload.goal or current_user.goal
    tastes = payload.taste or current_user.taste_prefs or []
    context = build_nutrition_context(current_user, goal_override=goal)
    favorite_profile = build_favorite_profile(session, current_user.id or 0)

    remaining_kcal: float | None = None
    if payload.craving and current_user.daily_calorie_target is not None:
        logs = session.exec(
            select(MealLog).where(MealLog.user_id == current_user.id)
        ).all()
        eaten = sum(
            log.calories_kcal for log in logs
            if log.eaten_at is not None and log.eaten_at.date() == date.today()
        )
        remaining_kcal = current_user.daily_calorie_target - eaten

    rows = recommend_recipes(
        recipes,
        extra,
        limit=payload.limit,
        max_time_minutes=payload.max_time_minutes,
        goal=goal,
        extra_ingredients=extra,
        taste_prefs=tastes,
        craving=payload.craving,
        remaining_kcal=remaining_kcal,
        exclude_allergens=current_user.allergens or [],
        exclude_ingredient_terms=context.avoid_terms,
        favorite_recipe_ids=favorite_profile["favorite_ids"],
        favorite_profile=favorite_profile,
        prefer_high_quality_protein=bool(
            getattr(current_user, "prefer_high_quality_protein", True)
        ),
    )
    result: dict = {"recommendations": rows, "engine": "rule"}
    if current_user.chronic_tags:
        for row in rows:
            row["health_warnings"] = recipe_risk_flags(session, current_user, row["recipe"])
    if payload.craving:
        result["remaining_kcal"] = remaining_kcal
    return result


@router.post("/generate", response_model=RecipeDraft, summary="制定菜谱（草稿，不写库）")
@ai_quota_guard
async def generate_recipe(
    payload: RecipeGenerateRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> RecipeDraft:
    user_id = current_user.id or 0
    cleaned = [
        str(name).strip()
        for name in [*payload.ingredients, *payload.extra_ingredients]
        if str(name).strip()
    ]
    if not cleaned:
        raise HTTPException(status_code=400, detail=EMPTY_INGREDIENTS_ERROR)
    if not has_main_ingredient(cleaned):
        raise HTTPException(status_code=400, detail=UNREASONABLE_INGREDIENTS_ERROR)
    if screen_health_question(" ".join(cleaned)).get("blocked"):
        raise HTTPException(status_code=400, detail=MEDICAL_REDLINE)
    if payload.goal == "none":
        # 用户主动选了「无」：仅本次生成不看档案里的健身目标；
        # 过敏、忌口、慢病/医疗约束仍由 nutrition_context 原样注入。
        context = build_nutrition_context(current_user, ignore_goal=True)
        chosen_goal = None
    else:
        context = build_nutrition_context(current_user, goal_override=payload.goal)
        chosen_goal = payload.goal or current_user.goal
    goal_label = GOAL_LABELS.get(chosen_goal, chosen_goal) if chosen_goal else None
    fast_local = settings.recipe_generate_fast_path
    if fast_local:
        references = []
    else:
        references = await run_in_threadpool(
            search_recipe_references,
            ingredients=payload.ingredients,
            extra_ingredients=payload.extra_ingredients,
            goal_label=goal_label,
        )
    usages: list[tuple[str, dict | None]] = []

    def _collect_usage(model: str, usage: dict | None) -> None:
        usages.append((model, usage))

    try:
        if fast_local:
            draft = generate_recipe_draft_local(
                ingredients=payload.ingredients,
                extra_ingredients=payload.extra_ingredients,
                goal=chosen_goal,
                cuisine=payload.cuisine,
                servings=payload.servings,
                context=context,
                session=session,
            )
            research_note = (
                "本地快速生成：未联网检索；做法与营养为通用草稿，保存前可修改。"
            )
        else:
            draft = await generate_recipe_draft(
                ingredients=payload.ingredients,
                extra_ingredients=payload.extra_ingredients,
                goal=chosen_goal,
                cuisine=payload.cuisine,
                servings=payload.servings,
                context=context,
                research_references=references,
                prefer_high_quality_protein=bool(
                    getattr(current_user, "prefer_high_quality_protein", True)
                ),
                on_usage=_collect_usage,
            )
            research_note = (
                f"已参考网络检索的 {len(references)} 条结果，并结合你的个人情况生成。"
                if references
                else "这次没有检索到可用的网络参考，已按食材和你的个人情况生成。"
            )
        updates: dict[str, Any] = {"research_note": research_note}
        if payload.cuisine:
            updates["cuisine"] = payload.cuisine.strip()[:30]
        updates["health_warnings"] = recipe_risk_flags(session, current_user, draft)
        return draft.model_copy(update=updates)
    except RecipeGenerationError as exc:
        message = str(exc)
        if message in {
            EMPTY_INGREDIENTS_ERROR,
            UNREASONABLE_INGREDIENTS_ERROR,
            CONFLICT_INGREDIENTS_ERROR,
        }:
            raise HTTPException(status_code=400, detail=message) from exc
        raise HTTPException(status_code=502, detail=GENERATION_ERROR) from exc
    finally:
        # 校验失败的重试也可能已消耗 token，同样记账。
        for model, usage in usages:
            await record_ai_usage_async(
                session.get_bind(),
                user_id=user_id,
                operation="recipe_generate",
                model=model,
                usage=usage,
            )


@router.post("/custom", response_model=Recipe, status_code=201, summary="保存我的菜谱")
def create_custom_recipe(
    payload: RecipeDraft,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Recipe:
    recipe_values = payload.model_dump(include=set(_DRAFT_FIELDS))
    recipe = Recipe(
        **recipe_values,
        source="ai",
        owner_id=current_user.id,
        is_custom=True,
    )
    session.add(recipe)
    session.commit()
    session.refresh(recipe)
    return recipe


@router.get("/mine", response_model=list[Recipe], summary="我的菜谱列表")
def my_recipes(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[Recipe]:
    return list(
        session.exec(
            select(Recipe)
            .where(Recipe.owner_id == current_user.id)
            .order_by(desc(col(Recipe.id)))
        ).all()
    )


def _favorite_payload(favorite: Favorite) -> dict:
    return {
        "id": favorite.id,
        "recipe_id": favorite.recipe_id,
        "note": favorite.note or "",
        "group_name": favorite.group_name,
        "created_at": favorite.created_at,
    }


def _clean_optional_text(value: str | None) -> str | None:
    text = (value or "").strip()
    return text or None


def _remember_group(user: User, name: str | None) -> None:
    if not name:
        return
    groups = list(user.favorite_groups or [])
    if name not in groups:
        groups.append(name)
        user.favorite_groups = groups


@router.get("/favorites", summary="我的收藏（可过滤分组）")
def list_favorites(
    group: str | None = Query(default=None, max_length=30),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    favorites = list(
        session.exec(
            select(Favorite)
            .where(Favorite.user_id == current_user.id)
            .order_by(desc(col(Favorite.created_at)), desc(col(Favorite.id)))
        ).all()
    )
    wanted_group = _clean_optional_text(group)
    result: list[dict] = []
    for favorite in favorites:
        if wanted_group is not None and favorite.group_name != wanted_group:
            continue
        recipe = session.get(Recipe, favorite.recipe_id)
        if recipe is None or not _visible(recipe, current_user):
            continue
        result.append({**_favorite_payload(favorite), "recipe": recipe})
    return result


@router.get("/favorites/groups", summary="我的收藏分组")
def favorite_groups(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    favorites = list(
        session.exec(select(Favorite).where(Favorite.user_id == current_user.id)).all()
    )
    counts: dict[str, int] = {}
    for favorite in favorites:
        if favorite.group_name:
            counts[favorite.group_name] = counts.get(favorite.group_name, 0) + 1
    names = list(dict.fromkeys([*(current_user.favorite_groups or []), *counts.keys()]))
    return [{"name": name, "count": counts.get(name, 0)} for name in names]


@router.get("/favorites/profile", summary="从收藏提取的口味与饮食画像")
def favorite_profile_view(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    return build_favorite_profile(session, current_user.id or 0)


@router.post("/favorites/groups", status_code=201, summary="创建自定义收藏分组")
def create_favorite_group(
    payload: FavoriteGroupCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="分组名不能为空")
    _remember_group(current_user, name)
    session.add(current_user)
    session.commit()
    return {"name": name, "groups": list(current_user.favorite_groups or [])}


@router.delete("/favorites/groups/{name}", status_code=204, summary="删除收藏分组")
def delete_favorite_group(
    name: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    current_user.favorite_groups = [
        group for group in (current_user.favorite_groups or []) if group != name
    ]
    favorites = session.exec(
        select(Favorite).where(
            Favorite.user_id == current_user.id, Favorite.group_name == name
        )
    ).all()
    for favorite in favorites:
        favorite.group_name = None
        session.add(favorite)
    session.add(current_user)
    session.commit()
    return Response(status_code=204)


@router.post("/{recipe_id}/favorite", summary="收藏 / 取消收藏（可带备注和分组）")
def toggle_favorite(
    recipe_id: int,
    payload: FavoriteToggleRequest | None = None,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    favorite = session.exec(
        select(Favorite).where(
            Favorite.user_id == current_user.id,
            Favorite.recipe_id == recipe_id,
        )
    ).first()
    desired = favorite is None
    if payload is not None and payload.favorite is not None:
        desired = payload.favorite

    if desired:
        if favorite is None:
            assert current_user.id is not None
            favorite = Favorite(
                user_id=current_user.id,
                recipe_id=recipe_id,
                note=(payload.note or "").strip() if payload is not None else "",
                group_name=_clean_optional_text(payload.group_name) if payload is not None else None,
            )
            session.add(favorite)
        elif payload is not None:
            if payload.note is not None:
                favorite.note = payload.note.strip()
            if payload.group_name is not None:
                favorite.group_name = _clean_optional_text(payload.group_name)
        if payload is not None:
            _remember_group(current_user, _clean_optional_text(payload.group_name))
            session.add(current_user)
        session.commit()
        session.refresh(favorite)
        return {"favorited": True, "favorite": _favorite_payload(favorite)}

    if favorite is not None:
        session.delete(favorite)
        session.commit()
    return {"favorited": False, "favorite": None}


@router.patch("/favorites/{favorite_id}", summary="改收藏备注或分组")
def update_favorite(
    favorite_id: int,
    payload: FavoriteUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    favorite = session.get(Favorite, favorite_id)
    if favorite is None or favorite.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="收藏不存在")
    updates = payload.model_dump(exclude_unset=True)
    if "note" in updates:
        favorite.note = (updates["note"] or "").strip()
    if "group_name" in updates:
        favorite.group_name = _clean_optional_text(updates["group_name"])
        _remember_group(current_user, favorite.group_name)
        session.add(current_user)
    session.add(favorite)
    session.commit()
    session.refresh(favorite)
    return {"favorited": True, "favorite": _favorite_payload(favorite)}


@router.delete("/favorites/{favorite_id}", status_code=204, summary="取消收藏")
def delete_favorite(
    favorite_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    favorite = session.get(Favorite, favorite_id)
    if favorite is None or favorite.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="收藏不存在")
    session.delete(favorite)
    session.commit()
    return Response(status_code=204)


class RecipeRatingIn(BaseModel):
    rating: int = Field(ge=1, le=5, description="1–5 星")


@router.post("/{recipe_id}/rate", summary="给菜谱打 1–5 星（同用户重复打分覆盖自己的旧分）")
def rate_recipe(
    recipe_id: int,
    payload: RecipeRatingIn,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or (recipe.owner_id is not None and recipe.owner_id != current_user.id):
        raise HTTPException(status_code=404, detail="菜谱不存在，或者不属于你")
    user_id = current_user.id or 0
    row = session.exec(
        select(RecipeRating).where(
            RecipeRating.user_id == user_id, RecipeRating.recipe_id == recipe_id
        )
    ).first()
    if row is None:
        session.add(
            RecipeRating(user_id=user_id, recipe_id=recipe_id, rating=payload.rating)
        )
    else:
        row.rating = payload.rating
        session.add(row)
    session.commit()
    ratings = list(
        session.exec(
            select(RecipeRating.rating).where(RecipeRating.recipe_id == recipe_id)
        ).all()
    )
    rating_count = len(ratings)
    rating_avg = round(sum(ratings) / rating_count, 2) if rating_count else None
    recipe.rating_avg = rating_avg
    recipe.rating_count = rating_count
    session.add(recipe)
    session.commit()
    return {
        "recipe_id": recipe_id,
        "my_rating": payload.rating,
        "rating_avg": rating_avg,
        "rating_count": rating_count,
    }


@router.get("/{recipe_id}/scale", summary="按人数换算用料和营养")
def scale_recipe_endpoint(
    recipe_id: int,
    servings: float = Query(gt=0, le=50),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    return scale_recipe(recipe, servings)


@router.get("/{recipe_id}/substitutions", summary="缺料替代建议")
def substitution_options(
    recipe_id: int,
    have: list[str] | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    available: list[str] = []
    for value in have or []:
        for part in value.replace("，", ",").replace("、", ",").replace("\n", ",").split(","):
            text = part.strip()
            if text and text not in available:
                available.append(text)
    return substitution_advice(recipe, available)


@router.get("/{recipe_id}/cooking-guide", summary="烹饪陪伴：每步计时点与踩坑提示")
def cooking_guide_endpoint(
    recipe_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    return build_cooking_guide(recipe)


@router.post("/{recipe_id}/cooking-ask", summary="烹饪陪伴：步骤答疑")
def cooking_ask_endpoint(
    recipe_id: int,
    payload: CookingQuestionRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    return answer_cooking_question(recipe, payload.question, payload.step_index)


class ReplaceIngredientRequest(BaseModel):
    ingredient: str = Field(min_length=1, max_length=40)
    replacement: str | None = Field(default=None, max_length=40)
    save: bool = False


@router.post("/{recipe_id}/replace-ingredient", summary="菜品替换：同营养量级换食材并重算每份营养（预览，可保存为新菜谱）")
def replace_ingredient_endpoint(
    recipe_id: int,
    payload: ReplaceIngredientRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    context = build_nutrition_context(current_user)
    try:
        result = replace_ingredient_preview(
            session,
            recipe,
            payload.ingredient,
            payload.replacement,
            exclude_terms=context.avoid_terms,
            user=current_user,
        )
    except RecipeReplaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result["saved"] = False
    result["saved_recipe_id"] = None
    if payload.save:
        new_data = result["new_per_serving"]
        new_title = (recipe.title + "（替换版）")[:60]
        new_recipe = Recipe(
            title=new_title,
            description=recipe.description,
            ingredients=result["ingredients"],
            steps=result["steps"],
            time_minutes=recipe.time_minutes,
            difficulty=recipe.difficulty,
            servings=recipe.servings,
            calories_kcal=int(round(new_data["calories_kcal"])),
            protein_g=round(new_data["protein_g"], 1),
            carbs_g=round(new_data["carbs_g"], 1),
            fat_g=round(new_data["fat_g"], 1),
            goal_tags=list(recipe.goal_tags or []),
            flavor_tags=list(recipe.flavor_tags or []),
            tasty_score=recipe.tasty_score,
            allergens=sorted(
                set(recipe.allergens or [])
                | set(
                    detect_allergens(
                        [new_title, *[
                            str(item.get("name") or "")
                            for item in result["ingredients"]
                            if isinstance(item, dict)
                        ]]
                    )
                )
            ),
            owner_id=current_user.id,
            cuisine=recipe.cuisine,
            meal_scenes=list(recipe.meal_scenes or []),
            tags=[*list(recipe.tags or []), "替换版"],
            is_custom=True,
            source="ai",
        )
        session.add(new_recipe)
        session.commit()
        session.refresh(new_recipe)
        result["saved"] = True
        result["saved_recipe_id"] = new_recipe.id
    return result


@router.get("/{recipe_id}/replace-options", summary="可替换的同营养量级食材候选")
def replace_options_endpoint(
    recipe_id: int,
    ingredient: str = Query(min_length=1, max_length=40),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    context = build_nutrition_context(current_user)
    return suggest_replacements(
        session, ingredient, exclude_terms=context.avoid_terms, user=current_user
    )


@router.get("/{recipe_id}/alternatives", summary="整道菜替换：每份热量接近 5% 以内的其他菜")
def recipe_alternatives_endpoint(
    recipe_id: int,
    limit: int = Query(default=3, ge=1, le=10),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    rows = list(
        session.exec(
            select(Recipe).where(or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id))
        ).all()
    )
    base = float(recipe.calories_kcal or 0)
    candidates = []
    for row in rows:
        if row.id == recipe.id or base <= 0:
            continue
        diff = float(row.calories_kcal or 0) - base
        if abs(diff) / base > 0.05:
            continue
        shared_scenes = len(set(row.meal_scenes or []) & set(recipe.meal_scenes or []))
        candidates.append((shared_scenes, -abs(float(row.protein_g or 0) - float(recipe.protein_g or 0)), row))
    candidates.sort(key=lambda item: (-item[0], -item[1], -(item[2].tasty_score or 0), item[2].title))
    return {
        "recipe_id": recipe.id,
        "title": recipe.title,
        "base_calories_per_serving": recipe.calories_kcal,
        "alternatives": [
            {
                "recipe_id": row.id,
                "title": row.title,
                "calories_kcal": row.calories_kcal,
                "protein_g": row.protein_g,
                "carbs_g": row.carbs_g,
                "fat_g": row.fat_g,
                "calorie_change_pct": round(abs(float(row.calories_kcal or 0) - base) / base * 100, 2),
                "shared_scenes": len(set(row.meal_scenes or []) & set(recipe.meal_scenes or [])),
            }
            for _, _, row in candidates[:limit]
        ],
        "note": "整道菜替换候选的每份热量与原菜相差不超过 5%；仍需自行确认过敏原与忌口。",
    }


_DRAFT_FIELDS = (
    "title", "description", "ingredients", "steps", "step_images", "time_minutes", "difficulty",
    "servings", "calories_kcal", "protein_g", "carbs_g", "fat_g", "goal_tags",
    "cuisine", "meal_scenes",
)


def _own_custom(recipe_id: int, current_user: User, session: Session) -> Recipe:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or recipe.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="菜谱不存在或不属于你")
    return recipe


@router.patch("/{recipe_id}", response_model=Recipe, summary="改我的菜谱（仅本人）")
def update_custom_recipe(
    recipe_id: int,
    payload: RecipeCustomUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Recipe:
    recipe = _own_custom(recipe_id, current_user, session)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return recipe
    merged = {field: getattr(recipe, field) for field in _DRAFT_FIELDS}
    merged.update(updates)
    try:
        draft = RecipeDraft.model_validate({**merged, "source": "ai"})
    except ValidationError as exc:
        detail = [
            {"loc": list(err.get("loc", [])), "msg": str(err.get("msg", "")), "type": err.get("type", "value_error")}
            for err in exc.errors()
        ]
        raise HTTPException(status_code=422, detail=detail) from exc
    values = draft.model_dump(exclude={"source"})
    for field in _DRAFT_FIELDS:
        setattr(recipe, field, values[field])
    session.add(recipe)
    session.commit()
    session.refresh(recipe)
    return recipe


@router.delete("/{recipe_id}", status_code=204, summary="删我的菜谱（仅本人）")
def delete_custom_recipe(
    recipe_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    recipe = _own_custom(recipe_id, current_user, session)
    for favorite in session.exec(select(Favorite).where(Favorite.recipe_id == recipe.id)).all():
        session.delete(favorite)
    for model in (CookHistory, MealLog, RecipeRating):
        for row in session.exec(select(model).where(model.recipe_id == recipe.id)).all():
            session.delete(row)
    session.delete(recipe)
    session.commit()
    return Response(status_code=204)


@router.get("/{recipe_id}", response_model=Recipe, summary="菜谱详情")
def get_recipe(
    recipe_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Recipe:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or not _visible(recipe, current_user):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    return recipe
