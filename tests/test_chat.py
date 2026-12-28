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
from app.models import ChatMessage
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

    fake = FakeLLM([
        FakeStream([], "tool_calls", [ToolCall("call_1", "get_fitness_profile", "{}")]),
        FakeStream(["你的饮食方向是普通。"], "stop"),
    ])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)

    response = client.post("/api/chat", headers=headers, json={"message": "我的饮食方向是什么？"})
    assert response.status_code == 200
    events, _ = _sse_events(response)
    types = [e["type"] for e in events]
    assert types == ["tool_call", "delta", "final"]
    assert events[0]["name"] == "get_fitness_profile"
    assert events[0]["summary"] == "已完成"
    assert events[1]["content"] == "你的饮食方向是普通。"
    assert events[2]["content"] == "你的饮食方向是普通。"
    assert events[2]["tools_used"] == ["get_fitness_profile"]
    assert events[2]["engine"] == "llm"

    # 消息已持久化
    with Session(engine) as session:
        rows = session.exec(select(ChatMessage).order_by(ChatMessage.id)).all()
        assert [r.role for r in rows] == ["user", "assistant"]
        assert rows[0].content == "我的饮食方向是什么？"
        assert rows[1].content == "你的饮食方向是普通。"

    hist = client.get("/api/chat/history", headers=headers).json()
    assert [m["role"] for m in hist] == ["user", "assistant"]
    assert fake.closed is True


def test_chat_cloud_recommendation_tools_expose_recipe_actions(ctx, monkeypatch) -> None:
    client, _engine = ctx
    headers = _register(client, "推荐按钮用户")
    fake = FakeLLM([
        FakeStream(
            [],
            "tool_calls",
            [ToolCall("call_recs", "recommend_recipes", '{"limit": 2}')],
        ),
        FakeStream(["推荐两道家常菜。"], "stop"),
    ])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)

    response = client.post(
        "/api/chat", headers=headers, json={"message": "推荐两道家常菜"}
    )
    assert response.status_code == 200
    events, _ = _sse_events(response)
    final = next(event for event in events if event["type"] == "final")
    actions = final["recommendations"]
    assert actions and all("id" in item and "title" in item for item in actions)
    history = client.get("/api/chat/history", headers=headers).json()
    assert history[-1]["recommendations"] == actions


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
    response = client.post("/api/chat", headers=headers, json=body)
    assert response.status_code == 200
    events, _ = _sse_events(response)
    final = next(event for event in events if event["type"] == "final")
    history = client.get("/api/chat/history", headers=headers).json()
    assert final["message_id"] == history[-1]["id"]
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


def test_chat_fallback_goal_selection_multi(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client, "健身聊天")
    profile = {
        "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
        "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
    }
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    assert client.put("/api/profile", headers=headers, json=profile).status_code == 200
    monkeypatch.setattr(
        agent_module, "LLMClient",
        lambda: LLMClient(api_key="", base_url="https://example.test"),
    )

    prompt = client.post(
        "/api/chat", headers=headers, json={"message": "我要选择健身目标"}
    )
    assert prompt.status_code == 200
    prompt_events, _ = _sse_events(prompt)
    prompt_final = next(e for e in prompt_events if e["type"] == "final")
    assert prompt_final["engine"] == "rule"
    assert "可以多选" in prompt_final["content"]
    assert "普通" in prompt_final["content"]

    chosen = client.post(
        "/api/chat", headers=headers, json={"message": "增肌、塑形，主目标增肌"}
    )
    chosen_events, _ = _sse_events(chosen)
    chosen_final = next(e for e in chosen_events if e["type"] == "final")
    assert "已保存健身目标" in chosen_final["content"]
    saved = client.get("/api/profile", headers=headers).json()
    assert saved["profile"]["direction"] == "fitness"
    assert saved["profile"]["fitness_goals"] == ["gain_muscle", "body_recomp"]
    assert saved["profile"]["goal"] == "gain_muscle"
    assert saved["targets"]["calorie_target_kcal"] == 2844

    medical = client.post(
        "/api/chat", headers=headers, json={"message": "我要切换到医疗健康模式"}
    )
    medical_events, _ = _sse_events(medical)
    medical_final = next(e for e in medical_events if e["type"] == "final")
    assert "医疗健康" in medical_final["content"]
    assert "不能替代医生" in medical_final["content"]
    assert client.get("/api/profile", headers=headers).status_code == 403
    state = client.get("/api/profile/direction", headers=headers).json()
    assert state["direction"] == "medical"
    assert state["fitness_goals"] == []
    assert state["primary_goal"] == "maintain"
