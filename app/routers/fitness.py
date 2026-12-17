"""饮食记录与今日进度（T-41，FR-20）。"""

from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlmodel import Session, select

from app.database import get_session
from app.deps import get_current_user
from app.models import MealLog, Recipe, User, utcnow
from app.schemas import DailyProgressOut, MealLogCreate, MealLogOut, ProgressBucketOut
from app.services.fitness import targets_for_user

router = APIRouter(prefix="/api/fitness", tags=["fitness"])


def _today() -> date:
    return datetime.now().astimezone().date()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return value.astimezone(timezone.utc)


def _local_date(value: datetime) -> date:
    return _as_utc(value).astimezone().date()


def _user_logs(session: Session, user_id: int) -> list[MealLog]:
    return list(
        session.exec(
            select(MealLog)
            .where(MealLog.user_id == user_id)
            .order_by(MealLog.eaten_at.desc(), MealLog.id.desc())
        ).all()
    )


def _day_logs(session: Session, user_id: int, day: date) -> list[MealLog]:
    return [log for log in _user_logs(session, user_id) if _local_date(log.eaten_at) == day]


@router.post("/meals", response_model=MealLogOut, status_code=201, summary="记一餐（菜谱或手工）")
def log_meal(
    payload: MealLogCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MealLog:
    recipe: Recipe | None = None
    if payload.recipe_id is not None:
        recipe = session.get(Recipe, payload.recipe_id)
        if recipe is None or (recipe.owner_id is not None and recipe.owner_id != current_user.id):
            raise HTTPException(status_code=404, detail="菜谱不存在，或者不属于你")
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
        dish_name = (payload.dish_name or "").strip() or recipe.title
    else:
        dish_name = (payload.dish_name or "").strip()
        if not dish_name:
            raise HTTPException(status_code=400, detail="请选择菜谱或填写菜名")
        if payload.calories_kcal is None:
            raise HTTPException(status_code=400, detail="手工记餐需要填写热量")
        calories = payload.calories_kcal
        protein = payload.protein_g or 0.0

    eaten_at = _as_utc(payload.eaten_at) if payload.eaten_at is not None else utcnow()
    log = MealLog(
        user_id=current_user.id or 0,
        recipe_id=recipe.id if recipe is not None else None,
        dish_name=dish_name,
        source="recipe" if recipe is not None else "manual",
        meal_type=payload.meal_type,
        servings=payload.servings,
        eaten_at=eaten_at,
        calories_kcal=int(calories),
        protein_g=float(protein),
    )
    session.add(log)
    session.commit()
    session.refresh(log)
    return log


@router.get("/meals", response_model=list[MealLogOut], summary="我的饮食记录（可按日期）")
def list_meals(
    day: date | None = Query(default=None, alias="date"),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[MealLog]:
    rows = _day_logs(session, current_user.id or 0, day) if day is not None else _user_logs(session, current_user.id or 0)
    return rows[:limit]


@router.delete("/meals/{meal_id}", status_code=204, summary="撤销一条饮食记录")
def delete_meal(
    meal_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    log = session.get(MealLog, meal_id)
    if log is None or log.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="饮食记录不存在")
    session.delete(log)
    session.commit()
    return Response(status_code=204)


@router.get("/progress", response_model=DailyProgressOut, summary="今日已摄入 / 目标 / 剩余")
def daily_progress(
    day: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> DailyProgressOut:
    target_day = day or _today()
    meals = _day_logs(session, current_user.id or 0, target_day)
    calories = round(sum(log.calories_kcal for log in meals), 1)
    protein = round(sum(log.protein_g for log in meals), 1)
    targets = targets_for_user(current_user)
    calorie_target = targets["calorie_target_kcal"] if targets is not None else None
    protein_target = targets["protein_target_g"] if targets is not None else None
    return DailyProgressOut(
        date=target_day,
        calories=ProgressBucketOut(
            consumed=calories,
            target=calorie_target,
            remaining=round(calorie_target - calories, 1) if calorie_target is not None else None,
        ),
        protein_g=ProgressBucketOut(
            consumed=protein,
            target=protein_target,
            remaining=round(protein_target - protein, 1) if protein_target is not None else None,
        ),
        meal_count=len(meals),
        meals=[MealLogOut.model_validate(log) for log in meals],
    )
