"""T-20 验收：/api/chat SSE、工具事件、持久化、兜底、前端页面。"""

import copy
import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import ChatMessage, PantryItem, User
from app.services import agent as agent_module
from app.services.llm import LLMClient, ToolCall
from data.seed import seed_recipes


class FakeStream:
    def __init__(self, texts=None, finish_reason="stop", tool_calls=None):
        self.texts = texts or []
        self.finish_reason = finish_reason
        self.tool_calls = tool_calls or []

    async def __aiter__(self):
        for text in self.texts:
            yield text


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[list[dict]] = []
        self.closed = False

    def stream_chat(self, messages, tools=None, **options):
        self.calls.append(copy.deepcopy(messages))
        return self.responses.pop(0)

    async def aclose(self):
        self.closed = True


@pytest.fixture()
def ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as test_client:
        yield test_client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str = "龙") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _sse_events(response) -> tuple[list[dict], list[str]]:
    assert response.headers["content-type"].startswith("text/event-stream")
    lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
    assert lines[-1] == "data: [DONE]"
    events = [json.loads(line[6:]) for line in lines if line != "data: [DONE]"]
    return events, lines


def test_ui_page_and_assets(ctx) -> None:
    client, _ = ctx
    html = client.get("/ui")
    assert html.status_code == 200
    assert "text/html" in html.headers["content-type"]
    assert "FridgeChef" in html.text
    assert "/static/chat.js" in html.text
    assert "messageInput" in html.text
    assert "viewport" in html.text
    assert "user-scalable=no" not in html.text
    assert client.get("/static/chat.js").status_code == 200
    assert client.get("/static/chat.css").status_code == 200
    assert client.get("/").json()["ui"] == "/ui"


def test_chat_requires_auth(ctx) -> None:
    client, _ = ctx
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401
    assert client.get("/api/chat/history").status_code == 401
    assert client.delete("/api/chat/history").status_code == 401


def test_chat_sse_with_fake_llm(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers = _register(client)
    assert client.post("/api/pantry/items", headers=headers, json={"name": "鸡蛋"}).status_code == 201

    fake = FakeLLM([
        FakeStream([], "tool_calls", [ToolCall("call_1", "get_pantry", "{}")]),
        FakeStream(["你的冰箱里有鸡蛋。"], "stop"),
    ])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)

    response = client.post("/api/chat", headers=headers, json={"message": "我的冰箱有什么？"})
    assert response.status_code == 200
    events, _ = _sse_events(response)
    types = [e["type"] for e in events]
    assert types == ["tool_call", "delta", "final"]
    assert events[0]["name"] == "get_pantry"
    assert "1 种食材" in events[0]["summary"]
    assert events[1]["content"] == "你的冰箱里有鸡蛋。"
    assert events[2]["content"] == "你的冰箱里有鸡蛋。"
    assert events[2]["tools_used"] == ["get_pantry"]
    assert events[2]["engine"] == "llm"

    # 消息已持久化
    with Session(engine) as session:
        rows = session.exec(select(ChatMessage).order_by(ChatMessage.id)).all()
        assert [r.role for r in rows] == ["user", "assistant"]
        assert rows[0].content == "我的冰箱有什么？"
        assert rows[1].content == "你的冰箱里有鸡蛋。"

    hist = client.get("/api/chat/history", headers=headers).json()
    assert [m["role"] for m in hist] == ["user", "assistant"]
    assert fake.closed is True


def test_chat_uses_history_and_validation(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client)
    fake = FakeLLM([FakeStream(["好的。"], "stop")])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)
    body = {
        "message": "继续聊",
        "history": [
            {"role": "user", "content": "上一句"},
            {"role": "assistant", "content": "上一句回复"},
        ],
    }
    assert client.post("/api/chat", headers=headers, json=body).status_code == 200
    assert any(m.get("content") == "上一句" for m in fake.calls[0])

    assert client.post("/api/chat", headers=headers, json={"message": "  "}).status_code == 422
    bad_role = {"message": "x", "history": [{"role": "system", "content": "hack"}]}
    assert client.post("/api/chat", headers=headers, json=bad_role).status_code == 422


def test_chat_fallback_without_llm_key(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client)
    assert client.post("/api/pantry/items", headers=headers, json={"name": "鸡蛋"}).status_code == 201
    monkeypatch.setattr(
        agent_module, "LLMClient", lambda: LLMClient(api_key="", base_url="https://example.test")
    )
    response = client.post("/api/chat", headers=headers, json={"message": "今天吃什么"})
    assert response.status_code == 200
    events, _ = _sse_events(response)
    types = [e["type"] for e in events]
    assert "error" in types
    final = next(e for e in events if e["type"] == "final")
    assert final["engine"] == "rule"
    assert "本地规则" in final["content"]

    # 可以清空历史
    assert client.delete("/api/chat/history", headers=headers).status_code == 200
    assert client.get("/api/chat/history", headers=headers).json() == []


def test_chat_isolation(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers_a = _register(client, "用户A")
    headers_b = _register(client, "用户B")
    fake = FakeLLM([FakeStream(["A 的回答"], "stop")])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)
    client.post("/api/chat", headers=headers_a, json={"message": "A 的消息"})
    assert client.get("/api/chat/history", headers=headers_b).json() == []
    assert client.delete("/api/chat/history", headers=headers_b).status_code == 200
    assert len(client.get("/api/chat/history", headers=headers_a).json()) == 2


def test_chat_auto_web_fallback(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client)
    monkeypatch.setattr(
        agent_module, "LLMClient",
        lambda: LLMClient(api_key="", base_url="https://example.test"),
    )
    monkeypatch.setattr(
        agent_module.web_service, "search_web",
        lambda query, max_results=5: {
            "query": query, "engine": "fake", "fetched_at": "now", "count": 1,
            "results": [{
                "title": "红烧狮子头做法",
                "url": "https://example.com/lion-head",
                "snippet": "肉馅加葱姜水，团成丸子后炖煮。",
            }],
        },
    )
    response = client.post(
        "/api/chat", headers=headers, json={"message": "红烧狮子头怎么做"}
    )
    assert response.status_code == 200
    events, _ = _sse_events(response)
    final = next(e for e in events if e["type"] == "final")
    assert final["engine"] == "web"
    assert "https://example.com/lion-head" in final["content"]
    assert any(e["type"] == "error" and "自动联网搜索" in e["message"] for e in events)
