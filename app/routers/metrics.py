"""进程内运行指标（需登录，避免对外暴露使用模式）。"""

from fastapi import APIRouter, Depends

from app.deps import get_current_user
from app.models import User
from app.services.metrics import metrics

router = APIRouter(prefix="/api", tags=["metrics"])


@router.get("/metrics", summary="运行指标（当前进程；不记录健康正文）")
def get_metrics(current_user: User = Depends(get_current_user)) -> dict:
    del current_user
    return metrics.snapshot()
