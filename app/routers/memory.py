"""用户长期记忆 API：查看、新增、修改、删除自己保存的稳定事实/偏好。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user
from app.models import User
from app.services import user_memory
from app.services.audit import record_audit

router = APIRouter(prefix="/api/memory", tags=["memory"])


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=240, description="要记住的稳定事实/偏好")
    kind: str = Field(default="fact", description="fact / preference / goal / routine")


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=240)
    kind: str | None = None


class MemorySettingsIn(BaseModel):
    enabled: bool


@router.get("", summary="我的长期记忆列表")
def list_memory(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    items = user_memory.list_user_memory(session, current_user.id or 0)
    return {
        "enabled": bool(current_user.memory_enabled),
        "items": [
            user_memory.memory_to_dict(item)
            for item in items[: user_memory.MAX_MEMORY_ITEMS]
        ],
        "limit": user_memory.MAX_MEMORY_ITEMS,
    }


@router.post("", status_code=201, summary="新增一条长期记忆")
def create_memory(
    payload: MemoryIn,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        item, created = user_memory.add_user_memory(
            session, current_user.id or 0, payload.content, kind=payload.kind, source="user"
        )
    except user_memory.MemoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"item": user_memory.memory_to_dict(item), "created": created}


@router.patch("/settings", summary="打开或关闭长期记忆（自动记忆）")
def update_memory_settings(
    payload: MemorySettingsIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """关闭只停止注入和写入，不删除已有记忆；重新开启后旧记忆继续生效。"""
    if current_user.memory_enabled == payload.enabled:
        return {"enabled": bool(current_user.memory_enabled)}
    current_user.memory_enabled = payload.enabled
    session.add(current_user)
    session.commit()
    record_audit(
        session,
        action="privacy.memory_enabled" if payload.enabled else "privacy.memory_disabled",
        user_id=current_user.id,
        request=request,
        detail={"enabled": payload.enabled},
    )
    return {"enabled": bool(current_user.memory_enabled)}


@router.patch("/{memory_id}", summary="修改一条长期记忆")
def update_memory(
    memory_id: int,
    payload: MemoryUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        item = user_memory.update_user_memory(
            session,
            current_user.id or 0,
            memory_id,
            content=payload.content,
            kind=payload.kind,
        )
    except user_memory.MemoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="记忆不存在或不属于你")
    return {"item": user_memory.memory_to_dict(item)}


@router.delete("/{memory_id}", status_code=204, summary="删除一条长期记忆")
def delete_memory(
    memory_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    if not user_memory.delete_user_memory(session, current_user.id or 0, memory_id):
        raise HTTPException(status_code=404, detail="记忆不存在或不属于你")
    return Response(status_code=204)
