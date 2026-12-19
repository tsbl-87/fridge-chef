"""饮食记录与今日进度（T-41，FR-20）。"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy import asc, desc
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import MealLog, Recipe, User, WeightLog, utcnow
from app.schemas import (
    DailyProgressOut,
    MealLogCreate,
    MealLogOut,
    ProgressBucketOut,
    WeightHistoryOut,
    WeightLogCreate,
    WeightLogOut,
    WeightPoint,
)
from app.services.ai_usage import enforce_ai_quota, record_ai_usage_async
from app.services.fitness import targets_for_user
from app.services.fitness_plan import (
    FitnessPlanError,
    build_fitness_meal_plan,
    list_shopping_items,
    save_shopping_items,
)
from app.services.vision import (
    MEAL_ESTIMATE_DISCLAIMER,
    MEAL_ESTIMATE_NOTICE,
    estimate_meal_from_image,
)
from app.services.weekly_report import build_weekly_report

router = APIRouter(prefix="/api/fitness", tags=["fitness"])


def _today() -> date:
    return datetime.now().astimezone().date()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return value.astimezone(UTC)


def _local_date(value: datetime) -> date:
    return _as_utc(value).astimezone().date()


def _user_logs(session: Session, user_id: int) -> list[MealLog]:
    return list(
        session.exec(
            select(MealLog)
            .where(MealLog.user_id == user_id)
            .order_by(desc(col(MealLog.eaten_at)), desc(col(MealLog.id)))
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
    source = "manual"
    if payload.recipe_id is not None and payload.estimated is not None:
        raise HTTPException(status_code=400, detail="菜谱和拍照估算不能同时提交")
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
        source = "recipe"
    elif payload.estimated is not None:
        dish_name = payload.estimated.dish_name.strip()
        if not dish_name:
            raise HTTPException(status_code=400, detail="请填写菜名")
        # T-65 拍照估算：只按份量缩放，不入账直到这一步确认。
        calories = round(payload.estimated.calories_kcal * payload.servings)
        protein = round(payload.estimated.protein_g * payload.servings, 1)
        source = "photo"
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
        source=source,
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


@router.post("/meals/estimate", summary="拍照记餐：上传餐盘图 → AI 估算草稿（不写库）")
async def estimate_meal(
    photo: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    user_id = current_user.id or 0
    await enforce_ai_quota(session.get_bind(), user_id)
    mime_type = (photo.content_type or "").strip().lower()
    if mime_type == "image/jpg":
        mime_type = "image/jpeg"
    if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=415, detail="只支持 JPG、PNG 或 WebP 图片。")
    image_bytes = await photo.read(10 * 1024 * 1024 + 1)
    if not image_bytes:
        raise HTTPException(status_code=400, detail="图片不能为空")
    if len(image_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="图片不能超过 10 MB。")

    usages: list[tuple[str, dict | None]] = []

    def _collect_usage(model: str, usage: dict | None) -> None:
        usages.append((model, usage))

    try:
        estimate = await estimate_meal_from_image(image_bytes, mime_type, on_usage=_collect_usage)
    finally:
        for model, usage in usages:
            await record_ai_usage_async(
                session.get_bind(),
                user_id=user_id,
                operation="vision_meal",
                model=model,
                usage=usage,
            )

    if estimate is None or not estimate.is_food or not estimate.dish_name.strip():
        return {
            "recognized": False,
            "notice": MEAL_ESTIMATE_NOTICE,
            "disclaimer": MEAL_ESTIMATE_DISCLAIMER,
        }
    return {
        "recognized": True,
        "dish_name": estimate.dish_name.strip(),
        "portion": estimate.portion,
        "calories_kcal": round(estimate.calories_kcal, 1),
        "protein_g": round(estimate.protein_g, 1),
        "carbs_g": estimate.carbs_g,
        "fat_g": estimate.fat_g,
        "confidence": estimate.confidence,
        "notice": "",
        "disclaimer": MEAL_ESTIMATE_DISCLAIMER,
        "source": "photo",
    }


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


@router.get("/report/weekly", summary="周报：最近 7 天体重/热量/蛋白/记录天数/建议")
def weekly_report(
    day: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    return build_weekly_report(session, current_user, end_day=day or _today())


@router.get("/meal-plan", summary="健身餐单：单日或单餐搭配（收藏优先）")
def fitness_meal_plan(
    scope: str = Query(default="day"),
    meal_type: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return build_fitness_meal_plan(
            session, current_user, scope=scope, meal_type=meal_type
        )
    except FitnessPlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/meal-plan/shopping-list", status_code=201, summary="把健身餐单采购清单存进购物清单")
def save_fitness_plan_shopping_list(
    scope: str = Query(default="day"),
    meal_type: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    try:
        plan = build_fitness_meal_plan(
            session, current_user, scope=scope, meal_type=meal_type
        )
    except FitnessPlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    items = save_shopping_items(session, current_user, plan)
    return {"count": len(items), "items": items}


@router.get("/shopping-list", summary="我的采购清单")
def my_shopping_list(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    items = list_shopping_items(session, current_user)
    return {"count": len(items), "items": items}


@router.post("/weight", response_model=WeightLogOut, status_code=201, summary="记一次体重")
def log_weight(
    payload: WeightLogCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> WeightLog:
    recorded_at = (
        _as_utc(payload.recorded_at) if payload.recorded_at is not None else utcnow()
    )
    log = WeightLog(
        user_id=current_user.id or 0,
        weight_kg=round(payload.weight_kg, 2),
        recorded_at=recorded_at,
    )
    session.add(log)
    session.commit()
    session.refresh(log)
    return log


@router.get("/weight", response_model=WeightHistoryOut, summary="体重历史、趋势与距目标")
def weight_history(
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> WeightHistoryOut:
    rows = list(
        session.exec(
            select(WeightLog)
            .where(WeightLog.user_id == current_user.id)
            .order_by(asc(col(WeightLog.recorded_at)), asc(col(WeightLog.id)))
        ).all()
    )
    records = rows[-limit:]
    trend = [
        WeightPoint(date=_local_date(row.recorded_at), weight_kg=row.weight_kg)
        for row in records
    ]
    latest = records[-1].weight_kg if records else None
    previous = records[-2].weight_kg if len(records) >= 2 else None
    change = round(latest - previous, 2) if latest is not None and previous is not None else None
    direction: Literal["up", "down", "stable"] | None = None
    if change is not None:
        direction = "down" if change < -0.01 else "up" if change > 0.01 else "stable"
    target = current_user.target_weight_kg
    return WeightHistoryOut(
        records=[WeightLogOut.model_validate(row) for row in records],
        trend=trend,
        latest_weight_kg=latest,
        previous_weight_kg=previous,
        change_kg=change,
        trend_direction=direction,
        target_weight_kg=target,
        distance_to_target_kg=(
            round(abs(latest - target), 2)
            if latest is not None and target is not None
            else None
        ),
    )
