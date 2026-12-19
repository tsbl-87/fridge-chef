"""T-162 购物清单 API：手动增删改、勾选完成、按菜谱一键加缺料。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import PantryItem, Recipe, ShoppingItem, User
from app.schemas import ShoppingItemCreate, ShoppingItemUpdate
from app.services.recipe_engine import match_recipe

router = APIRouter(prefix="/api/shopping", tags=["shopping"])


def _own_item(item_id: int, current_user: User, session: Session) -> ShoppingItem:
    item = session.get(ShoppingItem, item_id)
    if item is None or item.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="购物项不存在")
    return item


def _item_out(item: ShoppingItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "name": item.name,
        "quantity": item.quantity,
        "unit": item.unit,
        "done": item.done,
    }


@router.get("/items", summary="我的购物清单")
def list_items(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = list(
        session.exec(
            select(ShoppingItem)
            .where(ShoppingItem.user_id == current_user.id)
            .order_by(col(ShoppingItem.id))
        ).all()
    )
    items = [_item_out(row) for row in rows]
    return {"count": len(items), "items": items}


@router.post("/items", status_code=201, summary="加一项购物清单")
def create_item(
    payload: ShoppingItemCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    item = ShoppingItem(
        user_id=current_user.id or 0,
        name=payload.name,
        quantity=payload.quantity.strip() if payload.quantity else None,
        unit=payload.unit.strip() if payload.unit else None,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return _item_out(item)


@router.patch("/items/{item_id}", summary="改购物项（勾选完成、名称、数量、单位）")
def update_item(
    item_id: int,
    payload: ShoppingItemUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    item = _own_item(item_id, current_user, session)
    updates = payload.model_dump(exclude_unset=True)
    for field in ("name", "done"):
        if field in updates and updates[field] is None:
            raise HTTPException(status_code=422, detail=f"{field} 不能为空")
    if "name" in updates:
        updates["name"] = str(updates["name"]).strip()
        if not updates["name"]:
            raise HTTPException(status_code=422, detail="name 不能为空")
    for field in ("quantity", "unit"):
        if field in updates and isinstance(updates[field], str):
            updates[field] = updates[field].strip() or None
    for key, value in updates.items():
        setattr(item, key, value)
    session.add(item)
    session.commit()
    session.refresh(item)
    return _item_out(item)


@router.delete("/items/{item_id}", status_code=204, summary="删一个购物项")
def delete_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    item = _own_item(item_id, current_user, session)
    session.delete(item)
    session.commit()
    return Response(status_code=204)


@router.post("/from-recipe/{recipe_id}", status_code=201, summary="把这道菜缺的食材一键加进购物清单")
def add_missing_from_recipe(
    recipe_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or (recipe.owner_id is not None and recipe.owner_id != current_user.id):
        raise HTTPException(status_code=404, detail="菜谱不存在")
    pantry_names = list(
        session.exec(select(PantryItem.name).where(PantryItem.user_id == current_user.id)).all()
    )
    _, missing, _ = match_recipe(recipe, pantry_names)
    existing_names = {
        row.name.strip().lower()
        for row in session.exec(
            select(ShoppingItem).where(ShoppingItem.user_id == current_user.id)
        ).all()
    }
    added: list[ShoppingItem] = []
    for name in missing:
        key = name.strip().lower()
        if not key or key in existing_names:
            continue
        item = ShoppingItem(user_id=current_user.id or 0, name=name.strip(), quantity=None, unit=None)
        session.add(item)
        added.append(item)
        existing_names.add(key)
    session.commit()
    for item in added:
        session.refresh(item)
    return {"count": len(added), "items": [_item_out(item) for item in added]}
