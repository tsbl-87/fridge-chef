"""运行指标（进程内，需登录）+ 当前用户的持久 AI token 预算摘要 + Prometheus 文本输出。"""

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlmodel import Session

from app.database import get_session
from app.deps import get_current_user
from app.models import User
from app.services.ai_usage import usage_summary
from app.services.metrics import metrics, prometheus_text

router = APIRouter(prefix="/api", tags=["metrics"])


@router.get("/metrics", summary="运行指标（当前进程；不记录健康正文）与我的 AI 预算")
def get_metrics(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    snapshot = metrics.snapshot()
    snapshot["ai_budget"] = usage_summary(session, current_user.id or 0)
    return snapshot


@router.get(
    "/metrics/prometheus",
    summary="Prometheus text 0.0.4 指标（进程内指标 + 我的持久 AI 预算，需登录）",
    response_class=PlainTextResponse,
)
def get_metrics_prometheus(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> PlainTextResponse:
    snapshot = metrics.snapshot()
    snapshot["ai_budget"] = usage_summary(session, current_user.id or 0)
    return PlainTextResponse(
        prometheus_text(snapshot),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
