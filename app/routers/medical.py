"""慢病规则 API：规则配置、红黑榜、风险复盘、餐前校验、训练/休息日摄入标准。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user, get_medical_mode_user, get_profile_ready_user
from app.models import MealLog, User, utcnow
from app.services.diet_stats import build_progress, meal_logs_for_day
from app.services.fitness import targets_for_day_type
from app.services.food_nutrition import estimate_dish_profile
from app.services.medical_rules import (
    CHRONIC_TAGS,
    MEDICAL_DISCLAIMER,
    build_red_black_lists,
    build_risk_review,
    chronic_labels,
    day_limits,
    day_totals,
    evaluate_meal,
    meal_order_advice,
    normalize_purine_level,
)

router = APIRouter(
    prefix="/api/medical",
    tags=["medical-rules"],
    dependencies=[Depends(get_medical_mode_user)],
)


class MealRiskPreview(BaseModel):
    dish_name: str = Field(min_length=1, max_length=80)
    calories_kcal: float = Field(ge=0, le=5000)
    protein_g: float = Field(default=0, ge=0, le=500)
    carbs_g: float | None = Field(default=None, ge=0, le=1000)
    fat_g: float | None = Field(default=None, ge=0, le=1000)
    servings: float = Field(default=1, gt=0, le=20)
    added_sugar_g: float | None = Field(default=None, ge=0, le=1000)
    sodium_mg: float | None = Field(default=None, ge=0, le=20000)
    gi_value: int | None = Field(default=None, ge=0, le=150)
    purine_level: Literal["low", "medium", "high"] | None = None
    purine_mg: float | None = Field(default=None, ge=0, le=20000)


class ChronicTagsUpdate(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=4)
    medical_notes: str | None = Field(default=None, max_length=500)


@router.get("/rules", summary="慢病规则配置、上限、进餐顺序建议")
def medical_rules(current_user: User = Depends(get_current_user)) -> dict:
    tags = [tag for tag in (current_user.chronic_tags or []) if tag in CHRONIC_TAGS]
    options = [
        {"code": code, "label": item["label"], "focus": item["focus"]}
        for code, item in CHRONIC_TAGS.items()
    ]
    return {
        "options": options,
        "tags": tags,
        "tag_labels": chronic_labels(tags),
        "medical_notes": current_user.medical_notes or "",
        "limits": day_limits(current_user),
        "meal_order_advice": meal_order_advice(current_user),
        "disclaimer": MEDICAL_DISCLAIMER,
        "note": "规则是通用膳食参考；慢病标签可在档案页选择 / 修改。",
    }


@router.post("/chronic-tags", summary="设置或清空慢病标签（不需要重填整个身体档案）")
def set_chronic_tags(
    payload: ChronicTagsUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    from app.services.medical_rules import normalize_chronic_tags

    try:
        current_user.chronic_tags = normalize_chronic_tags(payload.tags)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if payload.medical_notes is not None:
        current_user.medical_notes = payload.medical_notes.strip() or None
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    tags = list(current_user.chronic_tags or [])
    return {
        "saved": True,
        "tags": tags,
        "tag_labels": chronic_labels(tags),
        "medical_notes": current_user.medical_notes or "",
        "limits": day_limits(current_user),
        "meal_order_advice": meal_order_advice(current_user),
        "message": "已保存病例。" if tags or current_user.medical_notes else "已清空病例。",
        "disclaimer": MEDICAL_DISCLAIMER,
    }


@router.get("/red-black-list", summary="按慢病标签给出食材红榜 / 黑榜")
def red_black_list(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    return build_red_black_lists(session, current_user)


@router.get("/risk-review", summary="周度风险复盘：标记高盐 / 高糖 / 高嘌呤 / 高脂并统计超限天数")
def risk_review(
    day: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    return build_risk_review(session, current_user, end_day=day or datetime.now().astimezone().date())


@router.post("/validate-meal", summary="餐食录入前校验：估算 GI / 钠 / 嘌呤 / 添加糖 / 脂肪并给风险提示")
def validate_meal(
    payload: MealRiskPreview,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    servings = float(payload.servings or 1)
    profile = estimate_dish_profile(
        session,
        payload.dish_name,
        calories_kcal=payload.calories_kcal * servings,
        protein_g=payload.protein_g * servings,
        carbs_g=None if payload.carbs_g is None else payload.carbs_g * servings,
        fat_g=None if payload.fat_g is None else payload.fat_g * servings,
        added_sugar_g=None if payload.added_sugar_g is None else payload.added_sugar_g * servings,
        sodium_mg=None if payload.sodium_mg is None else payload.sodium_mg * servings,
        gi_value=payload.gi_value,
        purine_level=normalize_purine_level(payload.purine_level),
        purine_mg=None if payload.purine_mg is None else payload.purine_mg * servings,
    )
    today = datetime.now().astimezone().date()
    candidate = MealLog(
        user_id=current_user.id or 0,
        dish_name=payload.dish_name,
        servings=servings,
        calories_kcal=int(round(payload.calories_kcal * servings)),
        protein_g=round(payload.protein_g * servings, 1),
        carbs_g=float(profile["carbs_g"]),
        fat_g=float(profile["fat_g"]),
        fiber_g=float(profile["fiber_g"]),
        added_sugar_g=float(profile["added_sugar_g"]),
        sodium_mg=float(profile["sodium_mg"]),
        gi_value=profile["gi_value"],
        purine_level=profile["purine_level"],
        purine_mg=profile["purine_mg"],
        eaten_at=utcnow(),
    )
    totals = day_totals([*meal_logs_for_day(session, current_user.id or 0, today), candidate])
    flags = evaluate_meal(
        current_user,
        {**profile, "calories_kcal": candidate.calories_kcal, "protein_g": candidate.protein_g},
        totals,
    )
    return {
        "dish_name": payload.dish_name,
        "servings": servings,
        "estimated": profile,
        "risk_flags": flags,
        "day_totals_with_this_meal": totals,
        "limits": day_limits(current_user),
        "disclaimer": MEDICAL_DISCLAIMER,
    }


@router.get("/day-targets", summary="训练日 / 休息日两套摄入标准（heat 与宏量）")
def day_targets(
    day_type: Literal["training", "rest", "normal"] = Query(default="rest"),
    current_user: User = Depends(get_profile_ready_user),
    session: Session = Depends(get_session),
) -> dict:
    del session
    try:
        targets = targets_for_day_type(current_user, day_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if targets is None:
        raise HTTPException(status_code=400, detail="先完善身体档案（性别、年龄、身高、体重、活动量）")
    return {
        "day_type": targets.get("day_type"),
        "day_type_label": targets.get("day_type_label"),
        "targets": targets,
        "training_days_per_week": current_user.training_days_per_week,
        "note": "训练日按目标热量 +150 kcal、脂肪供能比约 22%、蛋白质不变估算；休息日沿用基础目标。仅作健身参考，不构成医疗建议。",
    }


@router.get("/progress-extra", summary="今日额外字段：均衡度评分、慢病风险与运动调整（调试/前端用）")
def progress_extra(
    day: date | None = Query(default=None, alias="date"),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    target_day = day or datetime.now().astimezone().date()
    data = build_progress(session, current_user, target_day)
    return {key: data[key] for key in ("date", "balance", "warnings", "burned_kcal", "day_type", "day_type_label", "limits") if key in data}
