"""实时联网搜索接口（T-81 / FR-16）：给 Swagger 和前端一个直接入口。"""

from fastapi import APIRouter, Depends, HTTPException, Query

from app.config import settings
from app.deps import get_current_user
from app.models import User
from app.services import web as web_service
from app.services.rate_limit import enforce_rate_limit

router = APIRouter(prefix="/api/web", tags=["web"])


@router.get("/search", summary="实时联网搜索（Bing 网页结果）")
def search(
    query: str = Query(min_length=1, max_length=200),
    max_results: int = Query(default=5, ge=1, le=10),
    current_user: User = Depends(get_current_user),
) -> dict:
    enforce_rate_limit(
        "web-search",
        current_user.id or 0,
        limit=settings.ai_rate_limit_per_minute,
        window_seconds=60,
    )
    try:
        return web_service.search_web(query, max_results=max_results)
    except web_service.WebError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
