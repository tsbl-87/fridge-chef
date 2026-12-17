"""菜谱接口：list / detail / recommend（T-17）。"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlmodel import Session, select

from app.database import get_session
from app.deps import get_current_user
from app.models import MealLog, PantryItem, Recipe, User
from app.schemas import RecommendRequest
from app.services.recipe_engine import recommend_recipes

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
    )
    result: dict = {"recommendations": rows, "engine": "rule"}
    if payload.craving:
        result["remaining_kcal"] = remaining_kcal
    return result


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
