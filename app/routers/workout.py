"""今天练什么：动作库、状态降阶、轻打卡和站内训练提醒设置。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user
from app.models import User
from app.services import workout_coach
from app.services.audit import record_audit

router = APIRouter(prefix="/api/fitness/coach", tags=["workout-coach"])


class WorkoutCheckinIn(BaseModel):
    kind: Literal["workout", "rest"] = "workout"
    workout_id: str = Field(default="", max_length=64)
    minutes: int = Field(default=0, ge=0, le=180)
    energy_before: Literal["good", "ok", "tired"] = "ok"
    soreness_before: Literal["none", "mild", "strong"] = "none"
    note: str | None = Field(default=None, max_length=200)


class WorkoutPreferenceIn(BaseModel):
    reminder_enabled: bool = False
    reminder_time: str = Field(default="19:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    reminder_days: list[int] = Field(default_factory=list, min_length=1, max_length=7)
    weekly_goal: int = Field(default=3, ge=1, le=7)

    @field_validator("reminder_days")
    @classmethod
    def _unique_days(cls, value: list[int]) -> list[int]:
        if any(day < 1 or day > 7 for day in value):
            raise ValueError("提醒日必须是周一到周日的 1–7")
        return sorted(set(value))


@router.get("/exercises", summary="动作库（20 个动作的步骤、呼吸、常见错误、降阶与安全提示）")
def get_exercise_library(current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    return workout_coach.list_exercises()


@router.get("/today", summary="今天练什么：按状态生成 10/15/30 分钟课表并附带打卡状态")
def get_today_plan(
    energy: Literal["good", "ok", "tired"] = Query(default="ok"),
    minutes: Literal["10", "15", "30"] = Query(default="30"),
    soreness: Literal["none", "mild", "strong"] = Query(default="none"),
    pain: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    plan = workout_coach.build_daily_plan(
        current_user.goal,
        energy=energy,
        minutes=int(minutes),
        soreness=soreness,
        has_pain=pain,
    )
    plan["summary"] = workout_coach.build_summary(session, current_user)
    return plan


@router.get("/summary", summary="轻打卡统计：连续天数、本周进度、14 天日历与徽章")
def get_workout_summary(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return workout_coach.build_summary(session, current_user)


@router.post("/checkins", status_code=201, summary="轻打卡：完成训练或主动恢复日（同一天自动更新）")
def create_workout_checkin(
    payload: WorkoutCheckinIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        row = workout_coach.record_checkin(
            session,
            current_user,
            kind=payload.kind,
            workout_id=payload.workout_id,
            minutes=payload.minutes,
            energy_before=payload.energy_before,
            soreness_before=payload.soreness_before,
            note=payload.note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=400, detail="没有找到这套训练课") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        session,
        action="fitness.checkin_workout" if payload.kind == "workout" else "fitness.checkin_rest",
        user_id=current_user.id,
        request=request,
        detail={"workout_id": row.workout_id, "minutes": row.minutes},
    )
    return {
        "created_or_updated": row.checkin_date.isoformat(),
        "checkin": workout_coach._serialize_checkin(row),
        "summary": workout_coach.build_summary(session, current_user),
    }


@router.get("/preferences", summary="我的训练偏好与提醒设置")
def get_workout_preferences(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    pref = workout_coach.get_preferences(session, current_user.id or 0)
    return {"preferences": workout_coach.serialize_preferences(pref)}


@router.patch("/preferences", summary="设置每周训练目标与站内点名提醒")
def update_workout_preferences(
    payload: WorkoutPreferenceIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        pref = workout_coach.save_preferences(
            session,
            current_user,
            reminder_enabled=payload.reminder_enabled,
            reminder_time=payload.reminder_time,
            reminder_days=payload.reminder_days,
            weekly_goal=payload.weekly_goal,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        session,
        action="fitness.preferences_updated",
        user_id=current_user.id,
        request=request,
        detail={
            "reminder_enabled": pref.reminder_enabled,
            "weekly_goal": pref.weekly_goal,
        },
    )
    return {"preferences": workout_coach.serialize_preferences(pref)}


@router.post("/archive", summary="归档健身：立即可关闭提醒，历史训练与打卡保留")
def archive_fitness(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    pref = workout_coach.set_fitness_archived(session, current_user, True)
    record_audit(
        session,
        action="fitness.archived",
        user_id=current_user.id,
        request=request,
    )
    return {
        "preferences": workout_coach.serialize_preferences(pref),
        "summary": workout_coach.build_summary(session, current_user),
    }


@router.post("/restore", summary="恢复健身档案：不自动开启提醒，日志与打卡保留")
def restore_fitness(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    pref = workout_coach.set_fitness_archived(session, current_user, False)
    record_audit(
        session,
        action="fitness.restored",
        user_id=current_user.id,
        request=request,
    )
    return {
        "preferences": workout_coach.serialize_preferences(pref),
        "summary": workout_coach.build_summary(session, current_user),
    }
