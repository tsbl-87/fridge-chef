"""健身档案 + 营养目标接口（T-36/T-37，FR-17/18）。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user
from app.models import User
from app.schemas import NutritionTargets, ProfileOut, ProfileResponse, ProfileUpdate
from app.services.fitness import (
    apply_goal_choice,
    apply_profile_direction,
    normalize_goal_choice,
    profile_dict,
    profile_direction,
    selected_fitness_goals,
    targets_for_user,
)

router = APIRouter(prefix="/api/profile", tags=["profile"])


def _response(user: User) -> ProfileResponse:
    profile_data = profile_dict(user)
    targets_data = targets_for_user(user)
    if profile_data is None or targets_data is None:
        return ProfileResponse(profile=None, targets=None)
    profile_data = {
        **profile_data,
        "daily_calorie_target": user.daily_calorie_target,
        "protein_target_g": user.protein_target_g,
    }
    return ProfileResponse(
        profile=ProfileOut.model_validate(profile_data),
        targets=NutritionTargets.model_validate(targets_data),
    )


@router.get("", response_model=ProfileResponse, summary="我的健身档案 + 营养目标")
def get_profile(current_user: User = Depends(get_current_user)) -> ProfileResponse:
    return _response(current_user)


@router.put("", response_model=ProfileResponse, summary="保存健身档案并重算营养目标")
def put_profile(
    payload: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ProfileResponse:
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

    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return _response(current_user)


@router.get("/targets", response_model=NutritionTargets | None, summary="计算我的每日营养目标")
def get_targets(current_user: User = Depends(get_current_user)) -> NutritionTargets | None:
    targets_data = targets_for_user(current_user)
    if targets_data is None:
        return None
    return NutritionTargets.model_validate(targets_data)
