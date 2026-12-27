"""健身档案 + 营养目标接口（T-36/T-37，FR-17/18）。"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session

from app.config import settings
from app.database import get_session
from app.deps import get_current_user, get_profile_ready_user
from app.models import User
from app.schemas import NutritionTargets, ProfileOut, ProfileResponse, ProfileUpdate
from app.services.fitness import (
    apply_goal_choice,
    apply_profile_direction,
    is_default_profile,
    normalize_goal_choice,
    profile_dict,
    profile_direction,
    selected_fitness_goals,
    targets_for_user,
)
from app.services.medical_rules import normalize_chronic_tags

router = APIRouter(prefix="/api/profile", tags=["profile"])


class DirectionUpdate(BaseModel):
    """模式 tab 直接调用：不产生聊天消息，也不改变身体档案。"""

    direction: Literal["fitness", "healthy", "medical"]
    fitness_goals: list[str] | None = None
    primary_goal: str | None = None


class DirectionState(BaseModel):
    direction: str
    fitness_goals: list[str] = []
    primary_goal: str | None = None


def _response(user: User) -> ProfileResponse:
    profile_data = profile_dict(user)
    targets_data = targets_for_user(user)
    if profile_data is None or targets_data is None:
        return ProfileResponse(profile=None, targets=None)
    profile_data = {
        **profile_data,
        "daily_calorie_target": user.daily_calorie_target,
        "protein_target_g": user.protein_target_g,
        "chronic_tags": list(user.chronic_tags or []),
        "training_days_per_week": user.training_days_per_week,
    }
    return ProfileResponse(
        profile=ProfileOut.model_validate(profile_data),
        targets=NutritionTargets.model_validate(targets_data),
        initial=is_default_profile(user),
    )


@router.get("", response_model=ProfileResponse, summary="我的健身档案 + 营养目标")
def get_profile(current_user: User = Depends(get_profile_ready_user)) -> ProfileResponse:
    return _response(current_user)


@router.put("", response_model=ProfileResponse, summary="保存健身档案并重算营养目标")
def put_profile(
    payload: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ProfileResponse:
    if settings.app_env.strip().lower() in {"production", "prod"} and not current_user.sensitive_consent_version:
        raise HTTPException(
            status_code=403,
            detail="请先在设置页勾选并保存「敏感个人信息处理单独同意」，再填写健康档案。",
        )
    current_user.sex = payload.sex
    current_user.age = payload.age
    current_user.height_cm = payload.height_cm
    current_user.weight_kg = payload.weight_kg
    current_user.activity_level = payload.activity_level

    direction_change = payload.fitness_goals is not None or payload.goal is not None
    if not direction_change and profile_direction(current_user) == "medical":
        # 档案页只改身体数据时，不动聊天里选好的医疗健康模式。
        apply_profile_direction(current_user, "medical")
    else:
        goals: list[str]
        if payload.fitness_goals is not None:
            goals = list(payload.fitness_goals)
        elif payload.goal is not None:
            # 兼容只传单目标 goal 的旧客户端。
            goals = [] if payload.goal == "maintain" else [payload.goal]
        else:
            goals = selected_fitness_goals(current_user)
        primary: str | None = payload.goal
        if primary is None and payload.fitness_goals is None:
            current_goal = current_user.goal or "maintain"
            if current_goal in goals or (not goals and current_goal == "maintain"):
                primary = current_goal
        try:
            goals, primary = normalize_goal_choice(list(goals), primary)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        apply_goal_choice(current_user, goals, primary)

    if "target_weight_kg" in payload.model_fields_set:
        current_user.target_weight_kg = payload.target_weight_kg
    if payload.taste_prefs is not None:
        current_user.taste_prefs = list(dict.fromkeys(
            item.strip() for item in payload.taste_prefs if item and item.strip()
        ))
    if payload.allergens is not None:
        current_user.allergens = list(dict.fromkeys(
            item.strip().lower() for item in payload.allergens if item and item.strip()
        ))
    if payload.dietary_restrictions is not None:
        current_user.dietary_restrictions = list(dict.fromkeys(
            item.strip() for item in payload.dietary_restrictions if item and item.strip()
        ))
    if payload.medical_notes is not None:
        current_user.medical_notes = payload.medical_notes.strip() or None
    if payload.chronic_tags is not None:
        try:
            current_user.chronic_tags = normalize_chronic_tags(payload.chronic_tags)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if "training_days_per_week" in payload.model_fields_set:
        current_user.training_days_per_week = payload.training_days_per_week

    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return _response(current_user)


@router.get("/direction", response_model=DirectionState, summary="读取当前饮食方向")
def get_direction(current_user: User = Depends(get_current_user)) -> DirectionState:
    return DirectionState(
        direction=profile_direction(current_user),
        fitness_goals=selected_fitness_goals(current_user),
        primary_goal=current_user.goal,
    )


@router.post("/direction", response_model=DirectionState, summary="直接切换饮食方向")
def set_direction(
    payload: DirectionUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> DirectionState:
    """切换三个方向之一，不写入聊天记录，不向用户发送消息。"""
    fitness_goals = payload.fitness_goals if payload.direction == "fitness" else None
    primary_goal = payload.primary_goal if payload.direction == "fitness" else None
    try:
        apply_profile_direction(
            current_user,
            payload.direction,
            fitness_goals=fitness_goals,
            primary_goal=primary_goal,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return get_direction(current_user)


@router.get("/targets", response_model=NutritionTargets | None, summary="计算我的每日营养目标")
def get_targets(current_user: User = Depends(get_profile_ready_user)) -> NutritionTargets | None:
    targets_data = targets_for_user(current_user)
    if targets_data is None:
        return None
    return NutritionTargets.model_validate(targets_data)
