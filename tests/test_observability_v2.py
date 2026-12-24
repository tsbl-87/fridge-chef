"""T-124 可观测性 v2：结构化 JSON 访问日志、错误/工具指标、Prometheus 文本输出。"""

from __future__ import annotations

import json
import logging
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings
from app.database import get_session
from app.main import app
from app.services import agent as agent_module
from app.services.ai_usage import record_ai_usage
from app.services.llm import LLMError, ToolCall
from app.services.logging_setup import (
    JsonFormatter,
    access_event_fields,
    configure_logging,
)
from app.services.metrics import metrics, prometheus_text

ACCESS_LOGGER = logging.getLogger("fridgechef.access")


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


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


def _has_metric(
    text: str, name: str, *fragments: str, value: str | int | None = None
) -> bool:
    for line in text.splitlines():
        if not line.startswith(name + "{"):
            continue
        if value is not None and not line.endswith(" " + str(value)):
            continue
        if all(fragment in line for fragment in fragments):
            return True
    return False


def _register(client: TestClient, username: str = "观测用户") -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def test_json_formatter_and_access_event_fields() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        "fridgechef.access", logging.INFO, __file__, 1, "request ok", (), None
    )
    fields = access_event_fields(
        event="request",
        request_id="req-abc",
        method="POST",
        path="/api/chat",
        status=200,
        duration_ms=12.34,
        user_id=7,
        auth_source="cookie",
        client_ip="127.0.0.1",
    )
    for key, value in fields.items():
        setattr(record, key, value)
    payload = json.loads(formatter.format(record))
    assert payload["ts"].endswith("+00:00")
    assert payload["level"] == "INFO"
    assert payload["logger"] == "fridgechef.access"
    assert payload["event"] == "request"
    assert payload["request_id"] == "req-abc"
    assert payload["method"] == "POST"
    assert payload["path"] == "/api/chat"
    assert payload["status"] == 200
    assert payload["duration_ms"] == 12.3
    assert payload["user_id"] == 7
    assert payload["auth_source"] == "cookie"
    assert payload["client_ip"] == "127.0.0.1"
    # 未认证时不会出现 user_id 字段；也不包含 query / body / token。
    anonymous = access_event_fields(
        event="request", request_id="r", method="GET", path="/api/health", status=200,
        duration_ms=1.0,
    )
    assert "user_id" not in anonymous and "auth_source" not in anonymous
    assert "query" not in payload and "password" not in payload and "token" not in payload


def test_json_access_log_contains_request_id_and_authenticated_user(api, monkeypatch) -> None:
    client, _ = api
    capture = _Capture()
    # pytest 的 logging 插件在某些环境会禁用指定 logger；本测试要直接验证记录，先临时启用。
    previously_disabled = ACCESS_LOGGER.disabled
    ACCESS_LOGGER.disabled = False
    ACCESS_LOGGER.addHandler(capture)
    monkeypatch.setattr(settings, "log_json", True)
    configure_logging(True)
    try:
        health = client.get("/api/health", headers={"X-Request-ID": "trace-json-health"})
        assert health.status_code == 200
        headers, user_id = _register(client, "日志用户")
        me = client.get("/api/auth/me", headers={**headers, "X-Request-ID": "trace-json-me"})
        assert me.status_code == 200
        assert any(
            isinstance(handler.formatter, JsonFormatter) for handler in ACCESS_LOGGER.handlers
        )
    finally:
        configure_logging(False)
        ACCESS_LOGGER.removeHandler(capture)
        ACCESS_LOGGER.disabled = previously_disabled

    payloads = [json.loads(JsonFormatter().format(record)) for record in capture.records]
    health_payload = next(
        (p for p in payloads if p.get("request_id") == "trace-json-health"), None
    )
    assert health_payload is not None, (
        len(capture.records),
        [p.get("request_id") for p in payloads[-5:]],
        ACCESS_LOGGER.level,
        ACCESS_LOGGER.disabled,
        logging.root.manager.disable,
    )
    assert health_payload["event"] == "request"
    assert health_payload["method"] == "GET"
    assert health_payload["path"] == "/api/health"
    assert health_payload["status"] == 200
    assert "duration_ms" in health_payload and "client_ip" in health_payload
    assert "user_id" not in health_payload
    me_payload = next(p for p in payloads if p.get("request_id") == "trace-json-me")
    assert me_payload["user_id"] == user_id
    assert me_payload["auth_source"] == "bearer"
    assert me_payload["path"] == "/api/auth/me"


def test_metrics_records_llm_errors_and_tool_calls() -> None:
    metrics.reset()
    metrics.record_llm_usage("m", {"prompt_tokens": 1, "completion_tokens": 2})
    metrics.record_llm_error("LLMAPIError")
    metrics.record_llm_error("LLMAPIError")
    metrics.record_llm_error("LLMNotConfigured")
    metrics.record_tool_call("get_pantry", 10.0, ok=True)
    metrics.record_tool_call("web_search", 30.0, ok=False)
    snap = metrics.snapshot()
    assert snap["llm"]["errors"] == {"LLMAPIError": 2, "LLMNotConfigured": 1}
    assert snap["llm"]["errors_total"] == 3
    assert snap["tools"]["calls"] == 2
    assert snap["tools"]["errors"] == 1
    assert snap["tools"]["by_name"] == {"get_pantry": 1, "web_search": 1}
    assert snap["tools"]["duration_ms_total"] == 40.0
    assert snap["tools"]["avg_ms"] == 20.0
    metrics.reset()
    assert metrics.snapshot()["tools"]["calls"] == 0
    assert metrics.snapshot()["llm"]["errors_total"] == 0


def test_prometheus_endpoint_requires_auth_and_renders_metrics(api) -> None:
    client, engine = api
    headers, user_id = _register(client)
    assert client.get("/api/metrics/prometheus").status_code == 401
    metrics.reset()
    # 已认证 GET 应该计入 200 计数。
    client.get("/api/auth/me", headers=headers)
    with Session(engine) as session:
        record_ai_usage(
            session,
            user_id=user_id,
            operation="chat",
            model="m",
            usage={"prompt_tokens": 20, "completion_tokens": 5},
        )
    metrics.record_llm_usage("deepseek-test", {"prompt_tokens": 20, "completion_tokens": 5})
    metrics.record_tool_call("get_pantry", 3.0, ok=True)
    response = client.get("/api/metrics/prometheus", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    text = response.text
    assert "# TYPE fridgechef_requests_total counter" in text
    assert _has_metric(text, "fridgechef_requests_total", 'status="200"')
    assert _has_metric(text, "fridgechef_llm_calls_total", 'model="deepseek-test"')
    assert _has_metric(text, "fridgechef_llm_tokens_total", 'kind="prompt"', value=20)
    assert _has_metric(text, "fridgechef_tool_calls_total", 'tool="get_pantry"', value=1)
    assert "fridgechef_uptime_seconds" in text
    assert _has_metric(text, "fridgechef_ai_tokens_used_daily", value=25)
    assert _has_metric(
        text, "fridgechef_ai_tokens_limit_daily", value=settings.ai_daily_token_limit
    )
    assert "fridgechef_ai_tokens_percent_used_daily" in text
    # 每条样本带 worker_id 标签（多 worker 同端口抓取时不串 series）。
    assert _has_metric(text, "fridgechef_requests_total", 'worker_id="')
    snap2 = client.get("/api/metrics", headers=headers).json()
    assert snap2["process"]["worker_id"]
    assert isinstance(snap2["process"]["pid"], int)
    assert "# EOF" not in text
    # 快照 JSON 也包含新字段。
    snap = client.get("/api/metrics", headers=headers).json()
    assert snap["llm"]["errors_total"] == 0
    assert snap["tools"]["calls"] >= 1
    assert snap["requests"]["rate_limited"] == 0


def test_prometheus_scrape_token_is_aggregate_only(api, monkeypatch) -> None:
    client, _ = api
    monkeypatch.setattr(settings, "metrics_scrape_token", "scrape-token-123")
    assert client.get("/api/metrics/prometheus").status_code == 401
    wrong = client.get(
        "/api/metrics/prometheus", headers={"Authorization": "Bearer nope"}
    )
    assert wrong.status_code == 401
    scraped = client.get(
        "/api/metrics/prometheus",
        headers={"Authorization": "Bearer scrape-token-123"},
    )
    assert scraped.status_code == 200
    assert "fridgechef_uptime_seconds" in scraped.text
    # 抓取令牌视图不包含任何用户预算数据。
    assert "fridgechef_ai_tokens_used_daily" not in scraped.text
    headers, _ = _register(client)
    user_view = client.get("/api/metrics/prometheus", headers=headers)
    assert user_view.status_code == 200
    assert "fridgechef_ai_tokens_used_daily" in user_view.text


def test_prometheus_renders_errors_and_budget_usage() -> None:
    snap = metrics.snapshot()
    snap["llm"] = {
        "by_model": {"m": 1},
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cached_prompt_tokens": 2,
        "errors": {"LLMAPIError": 2},
    }
    snap["requests"]["rate_limited"] = 3
    snap["requests"]["server_errors"] = 1
    text = prometheus_text(snap)
    assert _has_metric(text, "fridgechef_llm_errors_total", 'kind="LLMAPIError"', value=2)
    assert _has_metric(text, "fridgechef_rate_limited_total", value=3)
    assert _has_metric(text, "fridgechef_server_errors_total", value=1)


class _FakeStream:
    def __init__(self, texts=None, finish_reason="stop", tool_calls=None, usage=None):
        self.texts = texts or []
        self.finish_reason = finish_reason
        self.tool_calls = tool_calls or []
        self.usage = usage

    async def __aiter__(self):
        for text in self.texts:
            yield text


class _FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.model = "fake-model"

    def stream_chat(self, messages, tools=None, **options):
        return self.responses.pop(0)

    async def aclose(self):
        pass


class _RaisingLLM:
    model = "raising-model"

    def stream_chat(self, *args, **kwargs):
        raise LLMError("模拟接口失败")

    async def aclose(self):
        pass


def test_agent_records_tool_calls_and_llm_errors_in_metrics(api, monkeypatch) -> None:
    client, _ = api
    headers, _ = _register(client, "指标代理用户")
    metrics.reset()
    fake = _FakeLLM([
        _FakeStream([], "tool_calls", [ToolCall("c1", "get_fitness_profile", "{}")], None),
        _FakeStream(["完成"], "stop", None, {"prompt_tokens": 3, "completion_tokens": 2}),
    ])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)
    response = client.post("/api/chat", headers=headers, json={"message": "我的目标是什么"})
    assert response.status_code == 200
    assert '"final"' in response.text
    snap = metrics.snapshot()
    assert snap["tools"]["calls"] == 1
    assert snap["tools"]["by_name"]["get_fitness_profile"] == 1
    assert snap["tools"]["errors"] == 0
    assert snap["llm"]["errors_total"] == 0

    monkeypatch.setattr(agent_module, "LLMClient", lambda: _RaisingLLM())
    fallback = client.post("/api/chat", headers=headers, json={"message": "我的目标是什么"})
    assert fallback.status_code == 200
    assert metrics.snapshot()["llm"]["errors"]["LLMError"] == 1
