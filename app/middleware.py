"""请求追踪与安全响应头（不记录请求体、query 或任何健康数据）。"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.services import tracing
from app.services.logging_setup import access_event_fields
from app.services.metrics import metrics
from app.services.request_origin import http_origin_allowed

access_log = logging.getLogger("fridgechef.access")
if not access_log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    access_log.addHandler(_handler)
access_log.setLevel(logging.INFO)
access_log.propagate = False

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class _BodyTooLarge(Exception):
    pass


def _max_body_bytes(path: str) -> int:
    """在解析请求体/表单和鉴权依赖之前就拒绝超大请求（含 chunked 无 Content-Length）。"""
    if path == "/api/vision/video-meal":
        return 41 * 1024 * 1024
    if path.startswith("/api/vision/"):
        return 11 * 1024 * 1024
    if path.startswith("/api/voice/"):
        return 6 * 1024 * 1024
    return 16 * 1024 * 1024
_APP_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)
# FastAPI 的 Swagger HTML 带一段内联初始化脚本，仅对本地文档页放宽内联脚本。
_DOCS_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


def _request_id(request: Request) -> str:
    candidate = request.headers.get("x-request-id", "")
    if _REQUEST_ID_RE.fullmatch(candidate):
        return candidate
    return uuid.uuid4().hex


async def security_and_request_log_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    request_id = _request_id(request)
    request.state.request_id = request_id
    origin = request.headers.get("origin")
    cross_origin = not http_origin_allowed(
        origin,
        request.headers.get("host"),
        request.headers.get("sec-fetch-site"),
    )
    limit = _max_body_bytes(request.url.path)
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            declared = int(content_length)
        except ValueError:
            declared = 0
        if declared > limit:
            return JSONResponse(status_code=413, content={"detail": "请求体过大，已拒绝。"})
    received = 0
    original_receive = request._receive

    async def _limited_receive():
        nonlocal received
        message = await original_receive()
        if message.get("type") == "http.request":
            received += len(message.get("body", b""))
            if received > limit:
                raise _BodyTooLarge()
        return message

    request._receive = _limited_receive
    started = time.perf_counter()
    carrier = tracing.carrier_from_headers(request.headers)
    with tracing.start_span(
        f"{request.method} {request.url.path}",
        kind=tracing.SpanKind.SERVER,
        attributes={
            "http.request.method": request.method,
            "url.path": request.url.path,
            "http.request.id": request_id,
        },
        carrier=carrier,
    ) as span:
        trace_id = tracing.trace_id_of(span)
        request.state.trace_id = trace_id
        try:
            if cross_origin:
                # 平台网关可能对任意 Origin 回显 ACAO/ACAC；应用层必须自己阻断，
                # 尤其是同站攻击者控制其他子域时，SameSite 不能替代来源校验。
                response = JSONResponse(
                    status_code=403,
                    content={"detail": "跨站请求已拒绝。"},
                )
            else:
                response = await call_next(request)
        except _BodyTooLarge:
            return JSONResponse(status_code=413, content={"detail": "请求体过大，已拒绝。"})
        except Exception:
            tracing.mark_error(span, "unhandled_exception")
            error_extra: dict = {
                "event": "request_failed",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
            }
            if getattr(request.state, "user_id", None) is not None:
                error_extra["user_id"] = request.state.user_id
            if trace_id:
                error_extra["trace_id"] = trace_id
            access_log.exception(
                "request_failed method=%s path=%s request_id=%s",
                request.method,
                request.url.path,
                request_id,
                extra=error_extra,
            )
            raise

        duration_ms = (time.perf_counter() - started) * 1000
        tracing.set_attributes(
            span,
            {
                "http.response.status_code": response.status_code,
                "duration_ms": round(duration_ms, 1),
            },
        )
        if response.status_code >= 500:
            tracing.mark_error(span, f"HTTP {response.status_code}")

    response.headers["X-Request-ID"] = request_id
    if trace_id:
        response.headers["X-Trace-ID"] = trace_id
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), geolocation=(), microphone=(self)"
    )
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    is_docs = request.url.path in {"/docs", "/redoc"}
    response.headers.setdefault(
        "Content-Security-Policy", _DOCS_CSP if is_docs else _APP_CSP
    )
    if request.url.path.startswith("/ui") or request.url.path.startswith("/static/") or is_docs:
        # 页面壳与静态资源每次使用前按 ETag 重新验证，避免继续展示旧布局。
        response.headers.setdefault("Cache-Control", "no-cache")
    if request.url.scheme == "https":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    client_ip = request.client.host if request.client is not None else None
    fields = access_event_fields(
        event="request",
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        duration_ms=duration_ms,
        user_id=getattr(request.state, "user_id", None),
        auth_source=getattr(request.state, "auth_source", None),
        client_ip=client_ip,
        trace_id=trace_id,
    )
    access_log.info(
        "request method=%s path=%s status=%s duration_ms=%.1f request_id=%s",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
        request_id,
        extra=fields,
    )
    metrics.record_request(status=response.status_code, duration_ms=duration_ms)
    return response
