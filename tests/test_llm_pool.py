"""T-121：共享 LLM HTTP 连接池（lifespan 管理、逐请求鉴权、测试注入与回退）。"""

from __future__ import annotations

import json
from collections.abc import Generator

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import AIUsageRecord, ChatMessage
from app.services.llm import (
    LLMClient,
    get_shared_http_client,
    set_shared_http_client,
)
from app.services.recipe_gen import generate_recipe_draft
from app.services.vision import recognize_dish


def _sse(*chunks: dict) -> bytes:
    lines = [f"data: {json.dumps(c, ensure_ascii=False)}" for c in chunks]
    lines.append("data: [DONE]")
    return ("\n\n".join(lines) + "\n\n").encode("utf-8")


def _chunk(content: str | None, finish: str | None = None) -> dict:
    return {
        "choices": [{
            "delta": {} if content is None else {"content": content},
            "finish_reason": finish,
        }]
    }


def _close_client(client: httpx.AsyncClient) -> None:
    anyio.run(client.aclose)


def test_lifespan_creates_and_closes_shared_http_client() -> None:
    assert get_shared_http_client() is None
    with TestClient(app) as client:
        shared = get_shared_http_client()
        assert shared is not None
        assert shared.is_closed is False
        assert client.get("/api/health").status_code == 200
    assert shared.is_closed is True
    assert get_shared_http_client() is None


def test_llm_client_reuses_shared_client_and_does_not_close_it() -> None:
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        return httpx.Response(200, content=_sse(_chunk("好", "stop")))

    shared = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    set_shared_http_client(shared)
    try:
        first = LLMClient(base_url="https://example.test", api_key="key-one", model="m")
        second = LLMClient(base_url="https://example.test", api_key="key-two", model="m")
        assert first._client is shared and first._owns_client is False
        assert second._client is shared

        async def run() -> None:
            text = await first.complete([{"role": "user", "content": "hi"}])
            assert text == "好"
            await first.aclose()
            assert shared.is_closed is False  # 共享 client 不归 LLMClient 关
            text2 = await second.complete([{"role": "user", "content": "hi"}])
            assert text2 == "好"
            await second.aclose()

        anyio.run(run)
        # 每个实例的 Authorization 逐请求带，不会串 key。
        assert seen_auth == ["Bearer key-one", "Bearer key-two"]
    finally:
        set_shared_http_client(None)
        _close_client(shared)


def test_explicit_transport_and_http_client_are_not_replaced_by_shared() -> None:
    shared = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    set_shared_http_client(shared)
    owner = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    try:
        own = LLMClient(
            base_url="https://example.test",
            api_key="k",
            transport=httpx.MockTransport(lambda _: httpx.Response(500)),
        )
        assert own._client is not shared and own._owns_client is True
        explicit = LLMClient(
            base_url="https://example.test", api_key="k", http_client=owner
        )
        assert explicit._client is owner and explicit._owns_client is False

        async def run() -> None:
            await own.aclose()
            await explicit.aclose()
            assert own._client.is_closed is True
            assert owner.is_closed is False
            assert shared.is_closed is False

        anyio.run(run)
    finally:
        set_shared_http_client(None)
        anyio.run(owner.aclose)
        _close_client(shared)


def test_vision_reuses_shared_http_client_and_parses_usage(monkeypatch) -> None:
    monkeypatch.setattr(settings, "vision_api_key", "test-vision-key")
    monkeypatch.setattr(settings, "vision_model", "test-vision-model")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        body = json.loads(request.content)
        seen["model"] = body.get("model")
        content = json.dumps(
            {"is_food": True, "kind": "dish", "dish_name": "番茄炒蛋", "main_ingredients": ["番茄"]},
            ensure_ascii=False,
        )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            },
        )

    shared = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    set_shared_http_client(shared)
    try:
        usage: list[dict] = []
        recognition = anyio.run(
            lambda: recognize_dish(
                b"fake-image", "image/png", on_usage=lambda _model, u: usage.append(u or {})
            )
        )
        assert recognition is not None and recognition.dish_name == "番茄炒蛋"
        assert seen["auth"] == "Bearer test-vision-key"
        assert seen["model"] == "test-vision-model"
        assert usage == [{"prompt_tokens": 5, "completion_tokens": 3}]
        assert shared.is_closed is False
    finally:
        set_shared_http_client(None)
        _close_client(shared)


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


def _recipe_json() -> str:
    return json.dumps({
        "title": "番茄鸡蛋测试菜",
        "description": "一份测试菜",
        "ingredients": [
            {"name": "鸡蛋", "amount": "2", "unit": "个"},
            {"name": "番茄", "amount": "1", "unit": "个"},
        ],
        "steps": ["鸡蛋打散。", "番茄切块。", "一起炒熟。"],
        "time_minutes": 15,
        "difficulty": "easy",
        "servings": 2,
        "calories_kcal": 280,
        "protein_g": 16,
        "carbs_g": 12,
        "fat_g": 18,
        "goal_tags": ["maintain"],
    }, ensure_ascii=False)


def test_chat_endpoint_uses_the_injected_shared_client(api, monkeypatch) -> None:
    client, engine = api
    monkeypatch.setattr(settings, "llm_api_key", "test-shared-key")
    monkeypatch.setattr(settings, "llm_model", "test-shared-model")
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append({"auth": request.headers.get("authorization"), "stream": body.get("stream")})
        return httpx.Response(
            200,
            content=_sse(
                _chunk("你好。", "stop"),
                {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}},
            ),
            headers={"content-type": "text/event-stream"},
        )

    shared = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    set_shared_http_client(shared)
    try:
        registered = client.post(
            "/api/auth/register", json={"username": "共享连接池用户", "password": "secret123"}
        )
        assert registered.status_code == 201
        headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
        response = client.post("/api/chat", headers=headers, json={"message": "你好"})
        assert response.status_code == 200
        assert '"type": "final"' in response.text
        assert "你好。" in response.text
        assert len(calls) == 1
        assert calls[0]["auth"] == "Bearer test-shared-key"
        assert calls[0]["stream"] is True
        # 请求结束后 shared client 仍开着；用量账本照常入账。
        assert shared.is_closed is False
        with Session(engine) as session:
            assert session.exec(select(ChatMessage)).all()
            usage_rows = session.exec(select(AIUsageRecord)).all()
        assert any(row.total_tokens == 9 for row in usage_rows)
    finally:
        set_shared_http_client(None)
        _close_client(shared)


def test_recipe_generation_uses_the_injected_shared_client(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_api_key", "test-shared-key")
    monkeypatch.setattr(settings, "llm_model", "test-shared-model")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        seen["model"] = body.get("model")
        seen["tools"] = body.get("tools")
        return httpx.Response(
            200,
            content=_sse(_chunk(_recipe_json(), "stop")),
            headers={"content-type": "text/event-stream"},
        )

    shared = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    set_shared_http_client(shared)
    try:
        draft = anyio.run(lambda: generate_recipe_draft(ingredients=["鸡蛋", "番茄"]))
        assert draft.title == "番茄鸡蛋测试菜"
        assert seen == {
            "auth": "Bearer test-shared-key",
            "model": "test-shared-model",
            "tools": None,
        }
        assert shared.is_closed is False
    finally:
        set_shared_http_client(None)
        _close_client(shared)
