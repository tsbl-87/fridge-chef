"""隐私权利：导出我的数据和删除我的账号（T-67）。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import (
    AIQuotaLock,
    AIQuotaReservation,
    AIUsageRecord,
    AuditEvent,
    ChatMessage,
    Conversation,
    CookHistory,
    ExerciseLog,
    Favorite,
    MealLog,
    MedicalActionCheckin,
    MedicalPreference,
    PantryItem,
    Recipe,
    RecipeRating,
    RefreshToken,
    Reminder,
    ShoppingItem,
    User,
    UserMemory,
    WeightLog,
    WorkoutCheckin,
    WorkoutPreference,
)
from app.security import verify_password
from app.services.ai_usage import usage_summary
from app.services.audit import recent_audit_events, record_audit
from app.services.auth_cookies import clear_auth_cookies

router = APIRouter(prefix="/api/me", tags=["me"])


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=72)


class PreferencesOut(BaseModel):
    prefer_high_quality_protein: bool


class PreferencesUpdate(BaseModel):
    prefer_high_quality_protein: bool


def _dump_rows(rows: list[Any]) -> list[dict[str, Any]]:
    return [row.model_dump(mode="json") for row in rows]


def _mine(session: Session, model: Any, user_id: int) -> list[dict[str, Any]]:
    rows = list(session.exec(select(model).where(model.user_id == user_id)).all())
    return _dump_rows(rows)


@router.get("/export", summary="导出我的全部个人数据（不含密码哈希）")
def export_my_data(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    user_id = current_user.id or 0
    profile_fields = (
        "sex",
        "age",
        "height_cm",
        "weight_kg",
        "activity_level",
        "goal",
        "fitness_goals",
        "profile_direction",
        "target_weight_kg",
        "daily_calorie_target",
        "protein_target_g",
        "fitness_scene",
        "taste_prefs",
        "allergens",
        "dietary_restrictions",
        "medical_notes",
        "chronic_tags",
        "training_days_per_week",
        "favorite_groups",
        "adaptive_tdee_kcal",
        "tdee_confidence",
        "tdee_updated_at",
        "sensitive_consent_version",
        "sensitive_consent_at",
        "memory_enabled",
        "prefer_high_quality_protein",
    )
    custom_recipes = list(
        session.exec(select(Recipe).where(Recipe.owner_id == user_id)).all()
    )
    exported = {
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "account": {
            "id": user_id,
            "username": current_user.username,
            "created_at": current_user.created_at.isoformat()
            if current_user.created_at
            else None,
        },
        "profile": {field: getattr(current_user, field) for field in profile_fields},
        "pantry_items": _mine(session, PantryItem, user_id),
        "custom_recipes": _dump_rows(custom_recipes),
        "favorites": _mine(session, Favorite, user_id),
        "meal_logs": _mine(session, MealLog, user_id),
        "weight_logs": _mine(session, WeightLog, user_id),
        "exercise_logs": _mine(session, ExerciseLog, user_id),
        "workout_checkins": _mine(session, WorkoutCheckin, user_id),
        "workout_preferences": _mine(session, WorkoutPreference, user_id),
        "medical_preferences": _mine(session, MedicalPreference, user_id),
        "medical_action_checkins": _mine(session, MedicalActionCheckin, user_id),
        "shopping_items": _mine(session, ShoppingItem, user_id),
        "reminders": _mine(session, Reminder, user_id),
        "cook_history": _mine(session, CookHistory, user_id),
        "chat_messages": _mine(session, ChatMessage, user_id),
        "conversations": _mine(session, Conversation, user_id),
        "user_memory": _mine(session, UserMemory, user_id),
        "recipe_ratings": _mine(session, RecipeRating, user_id),
        "ai_usage": _mine(session, AIUsageRecord, user_id),
        "audit_events": _mine(session, AuditEvent, user_id),
    }
    # 导出本身也要留痕（数据里能看到导出前的事件）。
    record_audit(session, action="privacy.export", user_id=user_id, request=request)
    return exported


@router.get("/audit-log", summary="我的最近安全审计事件（登录/刷新/登出/改名/导出/删号等）")
def my_audit_log(
    limit: int = 50,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    events = recent_audit_events(session, current_user.id or 0, limit)
    return {
        "count": len(events),
        "events": [event.model_dump(mode="json") for event in events],
    }


@router.get("/preferences", response_model=PreferencesOut, summary="我的推荐偏好")
def get_my_preferences(current_user: User = Depends(get_current_user)) -> PreferencesOut:
    return PreferencesOut(
        prefer_high_quality_protein=bool(getattr(current_user, "prefer_high_quality_protein", True))
    )


@router.patch("/preferences", response_model=PreferencesOut, summary="打开或关闭优质蛋白优先")
def update_my_preferences(
    payload: PreferencesUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> PreferencesOut:
    if bool(current_user.prefer_high_quality_protein) != payload.prefer_high_quality_protein:
        current_user.prefer_high_quality_protein = payload.prefer_high_quality_protein
        session.add(current_user)
        session.commit()
        session.refresh(current_user)
        record_audit(
            session,
            action=(
                "settings.protein_priority_enabled"
                if payload.prefer_high_quality_protein
                else "settings.protein_priority_disabled"
            ),
            user_id=current_user.id,
            request=request,
            detail={"prefer_high_quality_protein": payload.prefer_high_quality_protein},
        )
    return PreferencesOut(prefer_high_quality_protein=bool(current_user.prefer_high_quality_protein))


@router.get("/ai-usage", summary="我的 AI token 日/月用量与预算")
def my_ai_usage(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return usage_summary(session, current_user.id or 0)


@router.delete("", status_code=204, summary="删除我的账号及个人数据（需要当前密码）")
def delete_my_account(
    payload: DeleteAccountRequest,
    response: Response,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    if not verify_password(payload.password, current_user.password_hash):
        raise HTTPException(status_code=401, detail="密码不正确")
    user_id = current_user.id or 0
    custom_ids = [
        int(recipe.id)
        for recipe in session.exec(
            select(Recipe).where(Recipe.owner_id == user_id)
        ).all()
        if recipe.id is not None
    ]
    for model in (
        Favorite,
        PantryItem,
        ShoppingItem,
        Reminder,
        CookHistory,
        ChatMessage,
        Conversation,
        UserMemory,
        MealLog,
        ExerciseLog,
        WorkoutCheckin,
        WorkoutPreference,
        MedicalPreference,
        MedicalActionCheckin,
        WeightLog,
        RecipeRating,
        AIUsageRecord,
        AIQuotaReservation,
        AIQuotaLock,
        RefreshToken,
        AuditEvent,
    ):
        table_model = cast(Any, model)
        session.exec(delete(table_model).where(table_model.user_id == user_id))
    if custom_ids:
        # 自建菜谱可能被自己的收藏/记录/评分引用；先清引用再删菜谱。
        for model in (Favorite, CookHistory, MealLog, RecipeRating):
            table_model = cast(Any, model)
            session.exec(delete(table_model).where(table_model.recipe_id.in_(custom_ids)))
        session.exec(delete(Recipe).where(col(Recipe.owner_id) == user_id))
    session.delete(current_user)
    session.commit()
    clear_auth_cookies(response)
    # 该用户的审计事件已随账号删除；再留一条无 user_id 的匿名「账号已删除」记录。
    record_audit(session, action="privacy.account_deleted", request=request)
    if session.get_bind().dialect.name == "sqlite":
        try:
            sqlite_bind = cast(Any, session.get_bind())
            with sqlite_bind.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.exec_driver_sql("VACUUM")
                conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:  # noqa: BLE001 - 清理是尽力而为，不应让 204 失败重试产生不一致
            pass
