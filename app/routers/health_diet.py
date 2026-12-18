"""健康饮食合规入口（T-105）：通用科普、收藏优先筛选与医疗固定话术。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user
from app.models import User
from app.schemas import HealthDietRequest
from app.services.health_diet import (
    HealthDietError,
    build_health_diet_answer,
    build_health_diet_plan,
)

router = APIRouter(prefix="/api/health-diet", tags=["health-diet"])


@router.get("/plan", summary="健康饮食主题推荐（收藏优先，过滤不适配菜）")
def health_diet_plan(
    focus: str = Query(default="light"),
    limit: int = Query(default=5, ge=1, le=10),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return build_health_diet_plan(session, current_user, focus=focus, limit=limit)
    except HealthDietError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/advice", summary="健康饮食问答入口：通用原则或固定医疗红线话术")
def health_diet_advice(
    payload: HealthDietRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return build_health_diet_answer(
            session,
            current_user,
            question=payload.question,
            focus=payload.focus,
            limit=payload.limit,
        )
    except HealthDietError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
