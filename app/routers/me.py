"""隐私权利：导出我的数据和删除我的账号（T-67）。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlmodel import Session, select

from app.deps import get_current_user
from app.database import get_session
from app.models import (
    AIUsageRecord,
    ChatMessage,
    CookHistory,
    Favorite,
    MealLog,
    PantryItem,
    Recipe,
    RecipeRating,
    RefreshToken,
    Reminder,
    ShoppingItem,
    User,
    WeightLog,
)
from app.security import verify_password
from app.services.ai_usage import usage_summary
from app.services.auth_cookies import clear_auth_cookies

router = APIRouter(prefix="/api/me", tags=["me"])


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=72)


def _dump_rows(rows: list[Any]) -> list[dict[str, Any]]:
    return [row.model_dump(mode="json") for row in rows]


def _mine(session: Session, model: Any, user_id: int) -> list[dict[str, Any]]:
    rows = list(session.exec(select(model).where(model.user_id == user_id)).all())
    return _dump_rows(rows)


@router.get("/export", summary="导出我的全部个人数据（不含密码哈希）")
def export_my_data(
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
        "favorite_groups",
        "adaptive_tdee_kcal",
        "tdee_updated_at",
    )
    custom_recipes = list(
        session.exec(select(Recipe).where(Recipe.owner_id == user_id)).all()
    )
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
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
        "shopping_items": _mine(session, ShoppingItem, user_id),
        "reminders": _mine(session, Reminder, user_id),
        "cook_history": _mine(session, CookHistory, user_id),
        "chat_messages": _mine(session, ChatMessage, user_id),
        "recipe_ratings": _mine(session, RecipeRating, user_id),
        "ai_usage": _mine(session, AIUsageRecord, user_id),
    }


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
        MealLog,
        WeightLog,
        RecipeRating,
        AIUsageRecord,
        RefreshToken,
    ):
        session.exec(delete(model).where(model.user_id == user_id))
    if custom_ids:
        # 自建菜谱可能被自己的收藏/记录/评分引用；先清引用再删菜谱。
        for model in (Favorite, CookHistory, MealLog, RecipeRating):
            session.exec(delete(model).where(model.recipe_id.in_(custom_ids)))
        session.exec(delete(Recipe).where(Recipe.owner_id == user_id))
    session.delete(current_user)
    session.commit()
    clear_auth_cookies(response)
