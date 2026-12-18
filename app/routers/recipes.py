"""菜谱接口：list / detail / recommend（T-17）。"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import ValidationError
from sqlalchemy import or_
from starlette.concurrency import run_in_threadpool
from sqlmodel import Session, select

from app.database import get_session
from app.deps import get_current_user
from app.models import MealLog, PantryItem, Recipe, User
from app.schemas import RecipeCustomUpdate, RecipeGenerateRequest, RecommendRequest
from app.services.fitness import GOAL_LABELS
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import recommend_recipes
from app.services.recipe_gen import (
    EMPTY_INGREDIENTS_ERROR,
    GENERATION_ERROR,
    UNREASONABLE_INGREDIENTS_ERROR,
    RecipeDraft,
    RecipeGenerationError,
    generate_recipe_draft,
    has_main_ingredient,
)
from app.services.recipe_research import search_recipe_references

router = APIRouter(prefix="/api/recipes", tags=["recipes"])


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
        names,
    ]).lower()


@router.get("", response_model=list[Recipe], summary="菜谱列表（内置 + 我的）")
def list_recipes(
    query: str | None = Query(default=None, max_length=50),
    max_time: int | None = Query(default=None, ge=1, le=300),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[Recipe]:
    statement = (
        select(Recipe)
        .where(or_(Recipe.owner_id.is_(None), Recipe.owner_id == current_user.id))
        .order_by(Recipe.id)  # type: ignore[arg-type]
    )
    recipes = list(session.exec(statement).all())
    if max_time is not None:
        recipes = [r for r in recipes if r.time_minutes <= max_time]
    if query and query.strip():
        needle = query.strip().lower()
        recipes = [r for r in recipes if needle in _haystack(r)]
    return recipes


@router.post("/recommend", summary="按食材 + 目标 + 口味推荐")
def recommend(
    payload: RecommendRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    pantry_names = list(
        session.exec(
            select(PantryItem.name).where(PantryItem.user_id == current_user.id)
        ).all()
    )
    extra = [name.strip() for name in payload.extra_ingredients if name and name.strip()]
    if not pantry_names and not extra:
        raise HTTPException(status_code=400, detail="先添加食材")

    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(Recipe.owner_id.is_(None), Recipe.owner_id == current_user.id)
            )
        ).all()
    )
    goal = payload.goal or current_user.goal
    tastes = payload.taste or current_user.taste_prefs or []
    context = build_nutrition_context(current_user, goal_override=goal)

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
        pantry_names,
        limit=payload.limit,
        max_time_minutes=payload.max_time_minutes,
        goal=goal,
        extra_ingredients=extra,
        taste_prefs=tastes,
        craving=payload.craving,
        remaining_kcal=remaining_kcal,
        exclude_allergens=current_user.allergens or [],
        exclude_ingredient_terms=context.avoid_terms,
    )
    result: dict = {"recommendations": rows, "engine": "rule"}
    if payload.craving:
        result["remaining_kcal"] = remaining_kcal
    return result


@router.post("/generate", response_model=RecipeDraft, summary="制定菜谱（草稿，不写库）")
async def generate_recipe(
    payload: RecipeGenerateRequest,
    current_user: User = Depends(get_current_user),
) -> RecipeDraft:
    cleaned = [
        str(name).strip()
        for name in [*payload.ingredients, *payload.extra_ingredients]
        if str(name).strip()
    ]
    if not cleaned:
        raise HTTPException(status_code=400, detail=EMPTY_INGREDIENTS_ERROR)
    if not has_main_ingredient(cleaned):
        raise HTTPException(status_code=400, detail=UNREASONABLE_INGREDIENTS_ERROR)
    context = build_nutrition_context(current_user, goal_override=payload.goal)
    chosen_goal = payload.goal or current_user.goal
    goal_label = GOAL_LABELS.get(chosen_goal, chosen_goal) if chosen_goal else None
    references = await run_in_threadpool(
        search_recipe_references,
        ingredients=payload.ingredients,
        extra_ingredients=payload.extra_ingredients,
        goal_label=goal_label,
    )
    try:
        draft = await generate_recipe_draft(
            ingredients=payload.ingredients,
            extra_ingredients=payload.extra_ingredients,
            goal=chosen_goal,
            cuisine=payload.cuisine,
            servings=payload.servings,
            context=context,
            research_references=references,
        )
        research_note = (
            f"已参考网络检索的 {len(references)} 条结果，并结合你的个人情况生成。"
            if references
            else "这次没有检索到可用的网络参考，已按食材和你的个人情况生成。"
        )
        return draft.model_copy(update={"research_note": research_note})
    except RecipeGenerationError as exc:
        message = str(exc)
        if message in {EMPTY_INGREDIENTS_ERROR, UNREASONABLE_INGREDIENTS_ERROR}:
            raise HTTPException(status_code=400, detail=message) from exc
        raise HTTPException(status_code=502, detail=GENERATION_ERROR) from exc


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
            .order_by(Recipe.id.desc())  # type: ignore[arg-type]
        ).all()
    )


_DRAFT_FIELDS = (
    "title", "description", "ingredients", "steps", "time_minutes", "difficulty",
    "servings", "calories_kcal", "protein_g", "carbs_g", "fat_g", "goal_tags",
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
