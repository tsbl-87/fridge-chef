"""饮食记录与今日进度（T-41，FR-20）。"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy import asc, desc
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user, get_profile_ready_user
from app.models import ExerciseLog, MealLog, Recipe, User, WeightLog, utcnow
from app.schemas import (
    DailyProgressOut,
    ExerciseLogCreate,
    ExerciseLogOut,
    MealLogCreate,
    MealLogOut,
    MealLogUpdate,
    WeightHistoryOut,
    WeightLogCreate,
    WeightLogOut,
    WeightPoint,
)
from app.services.ai_usage import ai_quota_guard, record_ai_usage_async
from app.services.diet_stats import build_monthly_report, build_progress, local_day, meal_logs_for_day
from app.services.fitness import DEFAULT_PROFILE_RANGE, is_default_profile, targets_for_day_type
from app.services.fitness_plan import (
    FitnessPlanError,
    build_fitness_meal_plan,
    build_weekly_meal_plan,
    list_shopping_items,
    save_shopping_items,
)
from app.services.food_nutrition import estimate_dish_profile
from app.services.medical_rules import day_totals, evaluate_meal, normalize_purine_level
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
    return meal_logs_for_day(session, user_id, day)


def _enrich_meal(
    session: Session,
    user: User,
    name: str,
    *,
    calories: float,
    protein: float,
    carbs: float | None = None,
    fat: float | None = None,
    weight_g: float | None = None,
    fiber_g: float | None = None,
    added_sugar_g: float | None = None,
    sodium_mg: float | None = None,
    gi_value: int | None = None,
    purine_level: str | None = None,
    purine_mg: float | None = None,
    food_groups: list[str] | None = None,
    day: date,
    exclude_id: int | None = None,
) -> dict[str, Any]:
    """补齐宏量 / 风险字段并按“当天已吃 + 这一餐”计算慢病风险提示。"""
    profile = estimate_dish_profile(
        session,
        name,
        calories_kcal=calories,
        protein_g=protein,
        carbs_g=carbs,
        fat_g=fat,
        fiber_g=fiber_g,
        added_sugar_g=added_sugar_g,
        sodium_mg=sodium_mg,
        gi_value=gi_value,
        purine_level=normalize_purine_level(purine_level),
        purine_mg=purine_mg,
        food_groups=food_groups,
    )
    candidate = MealLog(
        user_id=user.id or 0,
        dish_name=name,
        calories_kcal=int(round(calories)),
        protein_g=round(float(protein), 1),
        carbs_g=float(profile["carbs_g"]),
        fat_g=float(profile["fat_g"]),
        fiber_g=float(profile["fiber_g"]),
        added_sugar_g=float(profile["added_sugar_g"]),
        sodium_mg=float(profile["sodium_mg"]),
        gi_value=profile["gi_value"],
        purine_level=profile["purine_level"],
        purine_mg=profile["purine_mg"],
    )
    others = [row for row in _day_logs(session, user.id or 0, day) if row.id != exclude_id]
    totals_after = day_totals([*others, candidate])
    profile["risk_flags"] = evaluate_meal(user, {**profile, "calories_kcal": calories, "protein_g": protein}, totals_after)
    profile["weight_g"] = weight_g
    return profile


@router.post("/meals", response_model=MealLogOut, status_code=201, summary="记一餐（菜谱 / 手工 / 拍照草稿 / 语音 / OCR）")
def log_meal(
    payload: MealLogCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MealLog:
    recipe: Recipe | None = None
    if payload.recipe_id is not None and payload.estimated is not None:
        raise HTTPException(status_code=400, detail="菜谱和拍照估算不能同时提交")
    carbs_input: float | None = payload.carbs_g
    fat_input: float | None = payload.fat_g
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
        if carbs_input is None and recipe.carbs_g is not None:
            carbs_input = round(float(recipe.carbs_g) * payload.servings, 1)
        if fat_input is None and recipe.fat_g is not None:
            fat_input = round(float(recipe.fat_g) * payload.servings, 1)
        dish_name = (payload.dish_name or "").strip() or recipe.title
        source = payload.source or "recipe"
    elif payload.estimated is not None:
        dish_name = payload.estimated.dish_name.strip()
        if not dish_name:
            raise HTTPException(status_code=400, detail="请填写菜名")
        # 拍照估算：只按份量缩放，不入账直到这一步确认。
        calories = round(payload.estimated.calories_kcal * payload.servings)
        protein = round(payload.estimated.protein_g * payload.servings, 1)
        if carbs_input is None and payload.estimated.carbs_g:
            carbs_input = round(payload.estimated.carbs_g * payload.servings, 1)
        if fat_input is None and payload.estimated.fat_g:
            fat_input = round(payload.estimated.fat_g * payload.servings, 1)
        source = payload.source or "photo"
    else:
        dish_name = (payload.dish_name or "").strip()
        if not dish_name:
            raise HTTPException(status_code=400, detail="请选择菜谱或填写菜名")
        if payload.calories_kcal is None:
            raise HTTPException(status_code=400, detail="手工记餐需要填写热量")
        calories = payload.calories_kcal
        protein = payload.protein_g or 0.0
        source = payload.source or "manual"

    eaten_at = _as_utc(payload.eaten_at) if payload.eaten_at is not None else utcnow()
    profile = _enrich_meal(
        session,
        current_user,
        dish_name,
        calories=float(calories),
        protein=float(protein),
        carbs=carbs_input,
        fat=fat_input,
        weight_g=payload.weight_g,
        fiber_g=payload.fiber_g,
        added_sugar_g=payload.added_sugar_g,
        sodium_mg=payload.sodium_mg,
        gi_value=payload.gi_value,
        purine_level=payload.purine_level,
        purine_mg=payload.purine_mg,
        food_groups=payload.food_groups,
        day=local_day(eaten_at),
    )
    log = MealLog(
        user_id=current_user.id or 0,
        recipe_id=recipe.id if recipe is not None else None,
        dish_name=dish_name,
        source=source,
        meal_type=payload.meal_type,
        servings=payload.servings,
        eaten_at=eaten_at,
        calories_kcal=int(round(calories)),
        protein_g=float(protein),
        weight_g=payload.weight_g,
        carbs_g=profile["carbs_g"],
        fat_g=profile["fat_g"],
        fiber_g=profile["fiber_g"],
        added_sugar_g=profile["added_sugar_g"],
        sodium_mg=profile["sodium_mg"],
        gi_value=profile["gi_value"],
        purine_level=profile["purine_level"],
        purine_mg=profile["purine_mg"],
        image_url=payload.image_url,
        food_groups=profile["food_groups"],
        risk_flags=profile["risk_flags"],
    )
    session.add(log)
    session.commit()
    session.refresh(log)
    return log


@router.get("/meals/{meal_id}", response_model=MealLogOut, summary="读取一条饮食记录")
def get_meal(
    meal_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MealLog:
    log = session.get(MealLog, meal_id)
    if log is None or log.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="饮食记录不存在")
    return log


@router.patch("/meals/{meal_id}", response_model=MealLogOut, summary="修改一条饮食记录并重算风险提示")
def update_meal(
    meal_id: int,
    payload: MealLogUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MealLog:
    log = session.get(MealLog, meal_id)
    if log is None or log.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="饮食记录不存在")
    fields = payload.model_fields_set
    old_servings = float(log.servings or 1)
    if "servings" in fields and payload.servings is not None and old_servings > 0:
        factor = float(payload.servings) / old_servings
        log.servings = float(payload.servings)
        for attr in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "added_sugar_g", "sodium_mg", "weight_g", "purine_mg"):
            current = getattr(log, attr, None)
            if current is not None:
                setattr(log, attr, float(current) * factor)
    if "dish_name" in fields and payload.dish_name is not None:
        log.dish_name = payload.dish_name.strip()
    if "meal_type" in fields and payload.meal_type is not None:
        log.meal_type = payload.meal_type
    if "eaten_at" in fields and payload.eaten_at is not None:
        log.eaten_at = _as_utc(payload.eaten_at)
    if "image_url" in fields:
        log.image_url = payload.image_url
    if "food_groups" in fields:
        log.food_groups = payload.food_groups
    for attr in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "added_sugar_g", "sodium_mg", "weight_g", "gi_value", "purine_level", "purine_mg"):
        if attr in fields:
            setattr(log, attr, getattr(payload, attr))
    if "purine_level" in fields and "purine_mg" not in fields:
        # 用户重设嘌呤等级但未填 mg 时，旧 mg 不能残留（否则“低”会带着 500mg 触发高嘌呤提醒）。
        log.purine_mg = None
    name = (log.dish_name or "").strip() or "未命名"
    profile = _enrich_meal(
        session,
        current_user,
        name,
        calories=float(log.calories_kcal or 0),
        protein=float(log.protein_g or 0),
        carbs=log.carbs_g,
        fat=log.fat_g,
        weight_g=log.weight_g,
        fiber_g=log.fiber_g,
        added_sugar_g=log.added_sugar_g,
        sodium_mg=log.sodium_mg,
        gi_value=log.gi_value,
        purine_level=log.purine_level,
        purine_mg=log.purine_mg,
        food_groups=log.food_groups,
        day=local_day(log.eaten_at),
        exclude_id=log.id,
    )
    log.calories_kcal = int(round(float(log.calories_kcal or 0)))
    log.protein_g = round(float(log.protein_g or 0), 1)
    log.carbs_g = float(profile["carbs_g"])
    log.fat_g = float(profile["fat_g"])
    log.fiber_g = float(profile["fiber_g"])
    log.added_sugar_g = float(profile["added_sugar_g"])
    log.sodium_mg = float(profile["sodium_mg"])
    log.gi_value = profile["gi_value"]
    log.purine_level = profile["purine_level"]
    log.purine_mg = profile["purine_mg"]
    log.food_groups = profile["food_groups"]
    log.risk_flags = profile["risk_flags"]
    session.add(log)
    session.commit()
    session.refresh(log)
    return log


@router.post("/meals/estimate", summary="拍照记餐：上传餐盘图 → AI 估算草稿（不写库）")
@ai_quota_guard
async def estimate_meal(
    photo: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    user_id = current_user.id or 0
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
    from starlette.concurrency import run_in_threadpool

    from app.routers.vision import _sanitize_image

    image_bytes, mime_type = await run_in_threadpool(_sanitize_image, image_bytes, mime_type)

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
        from app.services.vision import consume_vision_error

        if estimate is None and consume_vision_error("meal_estimate"):
            raise HTTPException(status_code=502, detail="视觉估算服务暂时不可用，请稍后重试或手动记一餐。")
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
    day_type: Literal["training", "rest", "normal"] | None = Query(
        default=None, description="健身训练日 / 休息日两套摄入标准；不传按基础目标"
    ),
    current_user: User = Depends(get_profile_ready_user),
    session: Session = Depends(get_session),
) -> DailyProgressOut:
    target_day = day or _today()
    data = build_progress(session, current_user, target_day, day_type=day_type)
    if is_default_profile(current_user):
        data["reference_profile"] = True
        data["reference_profile_note"] = (
            f"当前按系统参考画像（{DEFAULT_PROFILE_RANGE}）估算，不是你的真实身体数据；"
            "请到「健身档案」填写自己的数据后再参考热量和蛋白质目标。"
        )
    return DailyProgressOut.model_validate(data)


@router.get("/report/weekly", summary="周报：最近 7 天体重/热量/蛋白/记录天数/建议")
def weekly_report(
    day: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    return build_weekly_report(session, current_user, end_day=day or _today())


@router.get("/report/monthly", summary="月报：自然月热量/三大营养素日均、记录天数和建议")
def monthly_report(
    month: str | None = Query(default=None, description="YYYY-MM，默认本月"),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return build_monthly_report(session, current_user, month=month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/day-targets", summary="训练日 / 休息日两套摄入标准与宏量参考")
def day_targets(
    day_type: Literal["training", "rest", "normal"] = Query(default="rest"),
    current_user: User = Depends(get_profile_ready_user),
) -> dict:
    try:
        targets = targets_for_day_type(current_user, day_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if targets is None:
        raise HTTPException(status_code=400, detail="先完善身体档案（性别、年龄、身高、体重、活动量）")
    return targets


@router.get("/meal-plan", summary="餐单：单日 / 单餐 / 周度；训练日或休息日两套标准（收藏优先）")
def fitness_meal_plan(
    scope: str = Query(default="day"),
    meal_type: str | None = Query(default=None),
    day_type: Literal["training", "rest", "normal"] | None = Query(default=None),
    current_user: User = Depends(get_profile_ready_user),
    session: Session = Depends(get_session),
) -> dict:
    try:
        if scope == "week":
            return build_weekly_meal_plan(session, current_user, day_type=day_type)
        return build_fitness_meal_plan(
            session, current_user, scope=scope, meal_type=meal_type, day_type=day_type
        )
    except FitnessPlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/meal-plan/shopping-list", status_code=201, summary="把健身餐单采购清单存进购物清单")
def save_fitness_plan_shopping_list(
    scope: str = Query(default="day"),
    meal_type: str | None = Query(default=None),
    day_type: Literal["training", "rest", "normal"] | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    try:
        if scope == "week":
            raise FitnessPlanError("周度餐单请先选单日后再保存采购清单")
        plan = build_fitness_meal_plan(
            session, current_user, scope=scope, meal_type=meal_type, day_type=day_type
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


@router.post("/workouts", response_model=ExerciseLogOut, status_code=201, summary="记一次运动消耗（用于上调当日热量 / 蛋白质额度）")
def log_workout(
    payload: ExerciseLogCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ExerciseLog:
    name = (payload.exercise_name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写运动名称")
    logged_at = _as_utc(payload.logged_at) if payload.logged_at is not None else utcnow()
    burned = payload.calories_burned
    if burned is None:
        met = {"low": 2.8, "medium": 4.5, "high": 7.0}[payload.intensity]
        weight = float(current_user.weight_kg or 60)
        burned = round(met * 3.5 * weight / 200.0 * float(payload.duration_minutes or 0), 1)
    row = ExerciseLog(
        user_id=current_user.id or 0,
        exercise_name=name,
        duration_minutes=round(float(payload.duration_minutes or 0), 1),
        intensity=payload.intensity,
        calories_burned=round(float(burned), 1),
        note=(payload.note or "").strip() or None,
        logged_at=logged_at,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


@router.get("/workouts", summary="运动消耗记录与当日合计")
def list_workouts(
    day: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = list(
        session.exec(
            select(ExerciseLog)
            .where(ExerciseLog.user_id == current_user.id)
            .order_by(asc(col(ExerciseLog.logged_at)), asc(col(ExerciseLog.id)))
        ).all()
    )
    if day is not None:
        rows = [row for row in rows if local_day(row.logged_at) == day]
    total = round(sum(float(row.calories_burned or 0) for row in rows), 1)
    return {
        "date": day.isoformat() if day is not None else None,
        "count": len(rows),
        "total_burned_kcal": total,
        "protein_target_bonus_g": round(total * 3.0 / 100.0, 1),
        "workouts": [ExerciseLogOut.model_validate(row).model_dump(mode="json") for row in rows],
        "note": "运动消耗按记录值加到当日热量额度，并按每 100 kcal 约 3 g 蛋白质上调蛋白额度（估算）；仅作参考。",
    }


@router.delete("/workouts/{workout_id}", status_code=204, summary="删除一条运动消耗记录")
def delete_workout(
    workout_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    row = session.get(ExerciseLog, workout_id)
    if row is None or row.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="运动记录不存在")
    session.delete(row)
    session.commit()
    return Response(status_code=204)
