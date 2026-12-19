"""T-163 做菜历史：记下「我做过这道菜」并列出最近做过的菜。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import CookHistory, Recipe, User

router = APIRouter(prefix="/api/cook-history", tags=["cook-history"])


class CookHistoryIn(BaseModel):
    recipe_id: int


def _visible_recipe(recipe_id: int, user_id: int, session: Session) -> Recipe:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or (recipe.owner_id is not None and recipe.owner_id != user_id):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    return recipe


def _entry_out(row: CookHistory, recipe: Recipe) -> dict[str, Any]:
    return {
        "id": row.id,
        "recipe_id": row.recipe_id,
        "recipe_title": recipe.title,
        "cooked_at": row.cooked_at.isoformat(),
    }


@router.post("", status_code=201, summary="记下我做过这道菜")
def log_cook(
    payload: CookHistoryIn,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    user_id = current_user.id or 0
    recipe = _visible_recipe(payload.recipe_id, user_id, session)
    row = CookHistory(user_id=user_id, recipe_id=recipe.id or 0)
    session.add(row)
    session.commit()
    session.refresh(row)
    return _entry_out(row, recipe)


@router.get("", summary="最近做过的菜")
def list_cook_history(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = list(
        session.exec(
            select(CookHistory)
            .where(CookHistory.user_id == current_user.id)
            .order_by(col(CookHistory.id).desc())
            .limit(limit)
        ).all()
    )
    items = []
    for row in rows:
        recipe = session.get(Recipe, row.recipe_id)
        if recipe is not None:
            items.append(_entry_out(row, recipe))
    return {"count": len(items), "items": items}
