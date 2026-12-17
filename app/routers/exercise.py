"""健身运动推荐接口（T-83/T-84）：GET /api/fitness/exercises 与 /daily-advice。"""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_current_user
from app.models import User
from app.schemas import FitnessGoal
from app.services.exercise_engine import (
    GOAL_LABELS,
    load_exercises,
    recommend_scene_plans,
)
from app.services.fitness_advice import build_daily_advice

router = APIRouter(prefix="/api/fitness", tags=["fitness"])


@router.get("/exercises", summary="按健身目标推荐运动")
def get_exercises(
    goal: FitnessGoal | None = Query(default=None),
    level: Literal["beginner", "intermediate"] | None = Query(default=None),
    max_time_minutes: int | None = Query(default=None, ge=5, le=180),
    limit: int = Query(default=6, ge=1, le=20),
    current_user: User = Depends(get_current_user),
) -> dict:
    chosen = goal or current_user.goal
    if not chosen:
        raise HTTPException(
            status_code=400,
            detail="先告诉我想增肌、减脂、塑形、增重、减肥还是保持",
        )
    if chosen not in GOAL_LABELS:
        raise HTTPException(status_code=400, detail="健身目标无效")
    return recommend_scene_plans(
        load_exercises(),
        chosen,
        scene=current_user.fitness_scene,
        level=level,
        max_time_minutes=max_time_minutes,
        limit=limit,
    )


@router.get("/daily-advice", summary="今日健身建议（训练 / 恢复 + 营养 / 恢复提示）")
def get_daily_advice(
    goal: FitnessGoal | None = Query(default=None),
    on: date | None = Query(default=None, alias="date"),
    level: Literal["beginner", "intermediate"] | None = Query(default=None),
    max_time_minutes: int | None = Query(default=None, ge=5, le=180),
    current_user: User = Depends(get_current_user),
) -> dict:
    chosen = goal or current_user.goal
    if not chosen:
        raise HTTPException(
            status_code=400,
            detail="先告诉我想增肌、减脂、塑形、增重、减肥还是保持",
        )
    if chosen not in GOAL_LABELS:
        raise HTTPException(status_code=400, detail="健身目标无效")
    return build_daily_advice(
        chosen,
        on=on,
        level=level,
        max_time_minutes=max_time_minutes,
        scene=current_user.fitness_scene,
    )
