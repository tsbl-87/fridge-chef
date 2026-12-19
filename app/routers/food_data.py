"""公开营养数据库检索接口（USDA FoodData Central）。"""

from fastapi import APIRouter, Depends, HTTPException, Query

from app.config import settings
from app.deps import get_current_user
from app.models import User
from app.services import food_data as food_data_service
from app.services.rate_limit import enforce_rate_limit

router = APIRouter(prefix="/api/food-data", tags=["food-data"])


@router.get("/search", summary="查询公开营养数据库（USDA FoodData Central，每100g）")
def search(
    query: str = Query(min_length=1, max_length=200),
    max_results: int = Query(default=5, ge=1, le=10),
    current_user: User = Depends(get_current_user),
) -> dict:
    enforce_rate_limit(
        "food-data-search",
        current_user.id or 0,
        limit=settings.ai_rate_limit_per_minute,
        window_seconds=60,
    )
    try:
        return food_data_service.search_food_data(query, max_results=max_results)
    except food_data_service.FoodDataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
