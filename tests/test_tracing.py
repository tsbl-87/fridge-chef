"""T-127 OpenTelemetry 链路追踪（可选）：server span、W3C traceparent、LLM/工具子 span。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings
from app.database import get_session
from app.main import app
from app.services import agent as agent_module
from app.services import tracing
from app.services.llm import ToolCall


class FakeStream:
    def __init__(self, texts=None, finish_reason="stop", tool_calls=None, usage=None):
        self.texts = texts or []
        self.finish_reason = finish_reason
        self.tool_calls = tool_calls or []
        self.usage = usage

    async def __aiter__(self):
        for text in self.texts:
            yield text


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.model = "trace-fake-model"

    def stream_chat(self, messages, tools=None, **options):
        return self.responses.pop(0)

    async def aclose(self):
        pass


@pytest.fixture()
def exporter() -> Generator[InMemorySpanExporter, None, None]:
    exp = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exp))
    tracing.configure_tracing(provider)
    try:
        yield exp
    finally:
        tracing.configure_tracing(None)
        provider.shutdown()


@pytest.fixture()
def api() -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _spans_by_name(exporter: InMemorySpanExporter) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for span in exporter.get_finished_spans():
        grouped.setdefault(span.name, []).append(span)
    return grouped


def test_disabled_tracing_adds_no_trace_header_or_span(api) -> None:
    client, _ = api
    tracing.configure_tracing(None)
    response = client.get("/api/health", headers={"X-Request-ID": "no-trace-1"})
    assert response.status_code == 200
    assert "X-Trace-ID" not in response.headers


def test_server_span_and_traceparent_propagation(api, exporter) -> None:
    client, _ = api
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    parent_id = "00f067aa0ba902b7"
    response = client.get(
        "/api/health",
        headers={
            "X-Request-ID": "trace-http-1",
            "traceparent": f"00-{trace_id}-{parent_id}-01",
        },
    )
    assert response.status_code == 200
    assert response.headers["X-Trace-ID"] == trace_id
    spans = [s for s in exporter.get_finished_spans() if s.name == "GET /api/health"]
    assert len(spans) == 1
    span = spans[0]
    assert span.kind == SpanKind.SERVER
    assert format(span.context.trace_id, "032x") == trace_id
    assert span.parent is not None
    assert format(span.parent.span_id, "016x") == parent_id
    attrs = dict(span.attributes)
    assert attrs["http.request.method"] == "GET"
    assert attrs["url.path"] == "/api/health"
    assert attrs["http.response.status_code"] == 200
    assert attrs["http.request.id"] == "trace-http-1"
    assert "duration_ms" in attrs


def test_new_trace_id_is_generated_when_no_traceparent(api, exporter) -> None:
    client, _ = api
    response = client.get("/api/health", headers={"X-Request-ID": "trace-http-2"})
    assert response.status_code == 200
    trace_id = response.headers["X-Trace-ID"]
    assert len(trace_id) == 32
    span = next(s for s in exporter.get_finished_spans() if s.name == "GET /api/health")
    assert format(span.context.trace_id, "032x") == trace_id
    assert span.parent is None


def test_chat_creates_child_spans_for_llm_and_tools(api, exporter, monkeypatch) -> None:
    client, _ = api
    registered = client.post(
        "/api/auth/register", json={"username": "链路用户", "password": "secret123"}
    )
    assert registered.status_code == 201
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
    fake = FakeLLM([
        FakeStream([], "tool_calls", [ToolCall("c1", "get_fitness_profile", "{}")], None),
        FakeStream(
            ["完成"], "stop", None,
            {"prompt_tokens": 7, "completion_tokens": 3, "prompt_cache_hit_tokens": 2},
        ),
    ])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)
    exporter.clear()
    response = client.post("/api/chat", headers=headers, json={"message": "我的目标是什么"})
    assert response.status_code == 200
    trace_id = response.headers.get("X-Trace-ID")
    assert trace_id
    grouped = _spans_by_name(exporter)
    assert "POST /api/chat" in grouped
    llm_spans = grouped.get("llm.chat", [])
    assert len(llm_spans) == 2
    tool_spans = grouped.get("tool.get_fitness_profile", [])
    assert len(tool_spans) == 1
    tool = tool_spans[0]
    assert tool.attributes["tool.name"] == "get_fitness_profile"
    assert tool.attributes["tool.ok"] is True
    assert "tool.duration_ms" in tool.attributes
    usage_span = next(
        s for s in llm_spans if s.attributes.get("llm.usage.prompt_tokens") == 7
    )
    assert usage_span.attributes["llm.model"] == "trace-fake-model"
    assert usage_span.attributes["llm.usage.completion_tokens"] == 3
    assert usage_span.attributes["llm.usage.cached_prompt_tokens"] == 2
    assert usage_span.attributes["llm.finish_reason"] == "stop"
    all_trace_ids = {
        format(s.context.trace_id, "032x")
        for s in exporter.get_finished_spans()
        if s.name in {"POST /api/chat", "llm.chat", "tool.get_fitness_profile"}
    }
    assert all_trace_ids == {trace_id}
    # 所有子 span 在同一个请求 trace 下且都有父 span（server span 是根）。
    root_span = grouped["POST /api/chat"][0]
    assert root_span.parent is None
    assert all(s.parent is not None for s in llm_spans + tool_spans)


def test_otlp_http_exporter_actually_posts_spans(monkeypatch) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    posts: list[tuple[str, int]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("content-length", "0") or 0)
            self.rfile.read(length)
            posts.append((self.path, length))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-protobuf")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(settings, "otel_enabled", True)
        monkeypatch.setattr(
            settings,
            "otel_exporter_otlp_endpoint",
            f"http://127.0.0.1:{server.server_address[1]}/v1/traces",
        )
        monkeypatch.setattr(settings, "otel_exporter_timeout_seconds", 3.0)
        tracing.configure_tracing(None)
        provider = tracing.setup_tracing()
        try:
            with tracing.start_span("otlp.probe"):
                pass
            provider.force_flush(10000)
            assert posts and posts[0][0] == "/v1/traces" and posts[0][1] > 0
        finally:
            tracing.shutdown_tracing(provider)
    finally:
        server.shutdown()
        server.server_close()


def test_setup_tracing_sampling_ratio(monkeypatch) -> None:
    tracing.configure_tracing(None)
    monkeypatch.setattr(settings, "otel_enabled", True)
    monkeypatch.setattr(settings, "otel_exporter_otlp_endpoint", "")
    monkeypatch.setattr(settings, "otel_sample_ratio", 0.0)
    provider = tracing.setup_tracing()
    try:
        with tracing.start_span("sampled-out") as span:
            assert span is not None and span.is_recording() is False
    finally:
        tracing.shutdown_tracing(provider)
    monkeypatch.setattr(settings, "otel_sample_ratio", 1.0)
    provider = tracing.setup_tracing()
    try:
        with tracing.start_span("sampled-in") as span:
            assert span is not None and span.is_recording() is True
    finally:
        tracing.shutdown_tracing(provider)


def test_setup_tracing_respects_flag_and_shuts_down(monkeypatch) -> None:
    tracing.configure_tracing(None)
    monkeypatch.setattr(settings, "otel_enabled", False)
    assert tracing.setup_tracing() is None
    assert tracing.is_tracing_enabled() is False
    monkeypatch.setattr(settings, "otel_enabled", True)
    monkeypatch.setattr(settings, "otel_exporter_otlp_endpoint", "")
    provider = tracing.setup_tracing()
    try:
        assert provider is not None
        assert tracing.is_tracing_enabled() is True
    finally:
        tracing.shutdown_tracing(provider)
    assert tracing.is_tracing_enabled() is False
