"""T-167 菜谱检索问答 API。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import Recipe, User
from app.services.recipe_rag import answer_recipe_question

router = APIRouter(prefix="/api/recipe-rag", tags=["recipe-rag"])


class RagAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=3, ge=1, le=5)


@router.post("/ask", summary="查菜谱做法（字词向量检索 + 带出处回答，不调用 LLM）")
def ask_recipe_question(
    payload: RagAskRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id)
            )
        ).all()
    )
    return answer_recipe_question(payload.question, recipes, top_k=payload.top_k)
