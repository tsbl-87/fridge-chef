"""安全审计事件（持久化、可按用户查询；T-143）。

记录登录成功/失败、刷新、登出、改名、数据导出、删号等行为元数据：
action / outcome / created_at / user_id / request_id / client_ip / detail。
不记录密码、token、请求正文或健康数据值。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import Request
from sqlalchemy import desc
from sqlmodel import Session, col, select

from app.models import AuditEvent

MAX_DETAIL_CHARS = 500


def record_audit(
    session: Session,
    *,
    action: str,
    outcome: str = "success",
    user_id: int | None = None,
    request: Request | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditEvent:
    """写一条审计事件并提交；detail 只放非敏感的小 JSON（截断到 500 字符）。"""
    detail_text: str | None = None
    if detail:
        detail_text = json.dumps(detail, ensure_ascii=False, separators=(",", ":"))[
            :MAX_DETAIL_CHARS
        ]
    request_id = getattr(request.state, "request_id", None) if request is not None else None
    client_ip = (
        request.client.host if request is not None and request.client is not None else None
    )
    event = AuditEvent(
        user_id=user_id,
        action=action[:64],
        outcome=outcome[:16],
        request_id=request_id,
        client_ip=client_ip,
        detail=detail_text,
    )
    session.add(event)
    session.commit()
    return event


def recent_audit_events(session: Session, user_id: int, limit: int = 50) -> list[AuditEvent]:
    """当前用户最近的审计事件（新的在前）。"""
    safe_limit = max(1, min(int(limit), 200))
    statement = (
        select(AuditEvent)
        .where(AuditEvent.user_id == user_id)
        .order_by(desc(col(AuditEvent.id)))
        .limit(safe_limit)
    )
    return list(session.exec(statement).all())
