"""医疗提醒范围与医疗档案归档：默认关闭，只对医疗方向且已开启的用户生效。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user
from app.models import User
from app.services import medical_reminder
from app.services.audit import record_audit

router = APIRouter(prefix="/api/medical", tags=["medical-reminder"])


class MedicalReminderPreferenceIn(BaseModel):
    reminder_enabled: bool = False
    reminder_time: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    reminder_weekday: int = Field(default=1, ge=1, le=7)


@router.get("/reminder", summary="医疗提醒状态：是否启用、仅医疗方向生效、归档后停用")
def get_medical_reminder(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return medical_reminder.build_summary(session, current_user)


@router.patch("/reminder/preferences", summary="保存每周医疗提醒设置（必须医疗方向且未归档才可开启）")
def update_medical_reminder_preferences(
    payload: MedicalReminderPreferenceIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        medical_reminder.save_preferences(
            session,
            current_user,
            reminder_enabled=payload.reminder_enabled,
            reminder_time=payload.reminder_time,
            reminder_weekday=payload.reminder_weekday,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        session,
        action="medical.reminder_preferences_updated",
        user_id=current_user.id,
        request=request,
        detail={
            "reminder_enabled": payload.reminder_enabled,
            "reminder_weekday": payload.reminder_weekday,
        },
    )
    return medical_reminder.build_summary(session, current_user)


@router.post("/reminder/acknowledge", summary="确认本周医疗提醒，今天不再弹出")
def acknowledge_medical_reminder(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        medical_reminder.acknowledge_reminder(session, current_user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        session,
        action="medical.reminder_acknowledged",
        user_id=current_user.id,
        request=request,
    )
    return medical_reminder.build_summary(session, current_user)


@router.post("/archive", summary="归档医疗档案：立即关闭医疗提醒但保留病例与历史")
def archive_medical(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    medical_reminder.set_medical_archived(session, current_user, True)
    record_audit(
        session,
        action="medical.archived",
        user_id=current_user.id,
        request=request,
    )
    return medical_reminder.build_summary(session, current_user)


@router.post("/restore", summary="恢复医疗档案：提醒保持关闭，须用户重新开启")
def restore_medical(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    medical_reminder.set_medical_archived(session, current_user, False)
    record_audit(
        session,
        action="medical.restored",
        user_id=current_user.id,
        request=request,
    )
    return medical_reminder.build_summary(session, current_user)
