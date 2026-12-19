"""运行指标（进程内，需登录）+ 当前用户的持久 AI token 预算摘要 + Prometheus 文本输出。

`/api/metrics/prometheus` 还接受 `Authorization: Bearer <METRICS_SCRAPE_TOKEN>`（配置了 token 时），
供 Prometheus 抓取用；抓取视图只包含进程指标（不含任何用户预算数据）。
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlmodel import Session

from app.config import settings
from app.database import get_session
from app.deps import bearer_scheme, get_current_user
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


def _prometheus_viewer(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: Session = Depends(get_session),
) -> User | None:
    """返回 None 表示抓取令牌（只看进程指标）；否则回落到普通用户登录鉴权。"""
    expected = settings.metrics_scrape_token
    if (
        expected
        and credentials is not None
        and credentials.scheme.lower() == "bearer"
        and credentials.credentials
        and secrets.compare_digest(credentials.credentials, expected)
    ):
        return None
    return get_current_user(request, credentials, session)


@router.get(
    "/metrics/prometheus",
    summary="Prometheus text 0.0.4 指标（需登录；也接受 METRICS_SCRAPE_TOKEN 抓取令牌）",
    response_class=PlainTextResponse,
)
def get_metrics_prometheus(
    viewer: User | None = Depends(_prometheus_viewer),
    session: Session = Depends(get_session),
) -> PlainTextResponse:
    snapshot = metrics.snapshot()
    if viewer is not None:
        # 普通登录用户视图带自己的持久 AI 预算；抓取令牌视图不含任何用户数据。
        snapshot["ai_budget"] = usage_summary(session, viewer.id or 0)
    return PlainTextResponse(
        prometheus_text(snapshot),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
