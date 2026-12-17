"""我的冰箱：食材 CRUD（T-11，FR-03）。所有数据按 current_user 隔离。"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlmodel import Session, select

from app.database import get_session
from app.deps import get_current_user
from app.models import PantryItem, User, utcnow
from app.schemas import PantryBulkCreate, PantryItemCreate, PantryItemUpdate

router = APIRouter(prefix="/api/pantry", tags=["pantry"])


def _own_item(item_id: int, current_user: User, session: Session) -> PantryItem:
    item = session.get(PantryItem, item_id)
    if item is None or item.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="食材不存在")
    return item


def _expiry_sort_key(item: PantryItem) -> tuple[int, date]:
    """过期的排最前，其次按到期日升序，没有过期日的排最后。"""
    today = date.today()
    if item.expires_at is None:
        return (2, date.max)
    return (0 if item.expires_at < today else 1, item.expires_at)


@router.get("/items", response_model=list[PantryItem], summary="我的食材列表")
def list_items(
    expiring_in_days: int | None = Query(default=None, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[PantryItem]:
    items = list(session.exec(select(PantryItem).where(PantryItem.user_id == current_user.id)).all())
    if expiring_in_days is not None:
        cutoff = date.today() + timedelta(days=expiring_in_days)
        items = [i for i in items if i.expires_at is not None and i.expires_at <= cutoff]
    items.sort(key=_expiry_sort_key)
    return items


@router.post("/items", response_model=PantryItem, status_code=201, summary="加一个食材")
def create_item(
    payload: PantryItemCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> PantryItem:
    item = PantryItem(user_id=current_user.id or 0, **payload.model_dump())
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@router.post("/items/bulk", response_model=list[PantryItem], summary="批量加食材")
def create_items_bulk(
    payload: PantryBulkCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[PantryItem]:
    items = [PantryItem(user_id=current_user.id or 0, **p.model_dump()) for p in payload.items]
    session.add_all(items)
    session.commit()
    for item in items:
        session.refresh(item)
    return items


@router.patch("/items/{item_id}", response_model=PantryItem, summary="改食材")
def update_item(
    item_id: int,
    payload: PantryItemUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> PantryItem:
    item = _own_item(item_id, current_user, session)
    updates = payload.model_dump(exclude_unset=True)
    for field in ("name", "quantity", "unit"):
        if field in updates and updates[field] is None:
            raise HTTPException(status_code=422, detail=f"{field} 不能为空")
    for key, value in updates.items():
        setattr(item, key, value)
    item.updated_at = utcnow()
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@router.delete("/items/{item_id}", status_code=204, summary="删除食材")
def delete_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    item = _own_item(item_id, current_user, session)
    session.delete(item)
    session.commit()
    return Response(status_code=204)
