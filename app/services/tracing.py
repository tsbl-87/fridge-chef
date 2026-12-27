"""可选 OpenTelemetry 链路追踪（OTEL_ENABLED=1 才启用；默认关闭）。

- 每个 HTTP 请求一个 SERVER span（middleware），提取 W3C traceparent/tracestate 作为父上下文；
- 响应头 X-Trace-ID 暴露 trace_id；访问日志 JSON 的 trace_id 与之一致；
- run_agent 内的 LLM 调用、工具执行是子 span（带 model / tokens / tool / duration_ms 等属性）；
- 导出：设置 OTEL_EXPORTER_OTLP_ENDPOINT（如 http://127.0.0.1:4318/v1/traces）走 OTLP/HTTP。
- 测试通过 configure_tracing(InMemorySpanExporter 的 provider) 注入；不触碰全局 provider。
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

try:
    from opentelemetry import trace
    from opentelemetry.propagate import extract
    from opentelemetry.trace import SpanKind, Status, StatusCode
except ImportError:  # 轻量部署沙箱不装 OpenTelemetry：追踪保持关闭，业务不受影响
    class _NoopTrace:
        @staticmethod
        def get_tracer(*_args, **_kwargs):
            return None

    trace = _NoopTrace()  # type: ignore[assignment]

    def extract(*_args, **_kwargs):
        return None

    class SpanKind:
        INTERNAL = "INTERNAL"

    class Status:
        def __init__(self, *_args, **_kwargs):
            pass

    class StatusCode:
        ERROR = "ERROR"

from app.config import settings

_tracer: trace.Tracer = trace.get_tracer("fridgechef")
_configured = False


def configure_tracing(provider: trace.TracerProvider | None) -> None:
    """使用给定 provider 的 tracer（None 恢复 no-op / 全局 provider）。"""
    global _tracer, _configured
    if provider is None:
        _tracer = trace.get_tracer("fridgechef")
        _configured = False
    else:
        _tracer = provider.get_tracer("fridgechef")
        _configured = True


def is_tracing_enabled() -> bool:
    return _configured


def setup_tracing() -> Any | None:
    """按 settings 建 TracerProvider；未启用返回 None。返回值交给 shutdown_tracing。"""
    if not settings.otel_enabled:
        return None
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

    ratio = max(0.0, min(1.0, float(settings.otel_sample_ratio)))
    provider = TracerProvider(
        resource=Resource.create({"service.name": settings.otel_service_name}),
        sampler=ParentBased(root=TraceIdRatioBased(ratio)),
    )
    endpoint = settings.otel_exporter_otlp_endpoint.strip()
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )

        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(
                    endpoint=endpoint,
                    timeout=settings.otel_exporter_timeout_seconds,
                )
            )
        )
    configure_tracing(provider)
    return provider


def shutdown_tracing(provider: Any | None) -> None:
    if provider is not None:
        try:
            provider.shutdown()
        finally:
            configure_tracing(None)


def carrier_from_headers(headers: Mapping[str, str]) -> dict[str, str]:
    carrier: dict[str, str] = {}
    traceparent = headers.get("traceparent") or headers.get("Traceparent")
    tracestate = headers.get("tracestate") or headers.get("Tracestate")
    if traceparent:
        carrier["traceparent"] = traceparent
    if tracestate:
        carrier["tracestate"] = tracestate
    return carrier


def trace_id_of(span: Any) -> str | None:
    if span is None:
        return None
    try:
        context = span.get_span_context()
    except Exception:  # noqa: BLE001
        return None
    if not context or not context.is_valid:
        return None
    return format(context.trace_id, "032x")


@contextmanager
def start_span(
    name: str,
    *,
    kind: SpanKind = SpanKind.INTERNAL,
    attributes: dict[str, Any] | None = None,
    carrier: dict[str, str] | None = None,
) -> Iterator[Any | None]:
    """开启当前 span；未启用时 yield None（调用方需判空）。"""
    if not _configured:
        yield None
        return
    ctx = extract(carrier) if carrier else None
    with _tracer.start_as_current_span(name, context=ctx, kind=kind) as span:
        if attributes:
            for key, value in attributes.items():
                if value is not None:
                    span.set_attribute(key, value)
        try:
            yield span
        except Exception as exc:  # noqa: BLE001
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


def mark_error(span: Any | None, reason: str = "") -> None:
    if span is not None:
        span.set_status(Status(StatusCode.ERROR, reason or None))


def set_attributes(span: Any | None, attributes: dict[str, Any]) -> None:
    if span is None:
        return
    for key, value in attributes.items():
        if value is not None:
            span.set_attribute(key, value)
