"""Conversation list: auto title from first user message, rename, isolation and legacy fallback."""

from __future__ import annotations

import copy
import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import ChatMessage, Conversation, User
from app.services import agent as agent_module
from app.services import conversations as conversation_service


class FakeStream:
    def __init__(self, texts):
        self.texts = list(texts)
        self.finish_reason = "stop"
        self.tool_calls = []

    async def __aiter__(self):
        for text in self.texts:
            yield text


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[list[dict]] = []
        self.closed = False

    def stream_chat(self, messages, tools=None, **options):
        self.calls.append(copy.deepcopy(messages))
        return FakeStream([self.replies.pop(0)])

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

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as test_client:
        yield test_client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _sse_events(response) -> list[dict]:
    assert response.status_code == 200
    lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
    return [json.loads(line[6:]) for line in lines if line != "data: [DONE]"]


def test_conversation_list_create_rename_and_ownership(ctx) -> None:
    client, _ = ctx
    a = _register(client, "对话甲")
    b = _register(client, "对话乙")

    assert client.get("/api/chat/conversations").status_code == 401
    created = client.post("/api/chat/conversations", headers=a)
    assert created.status_code == 201
    first = created.json()
    assert first["title"] == "新对话"
    assert first["title_is_auto"] is True
    cid = first["id"]

    second = client.post("/api/chat/conversations", headers=a).json()
    listed = client.get("/api/chat/conversations", headers=a).json()
    assert {item["id"] for item in listed} == {cid, second["id"]}

    renamed = client.patch(
        f"/api/chat/conversations/{cid}", headers=a, json={"title": "我的早餐记录"}
    )
    assert renamed.status_code == 200
    data = renamed.json()
    assert data["title"] == "我的早餐记录" and data["title_is_auto"] is False

    assert client.patch(
        f"/api/chat/conversations/{cid}", headers=b, json={"title": "偷改"}
    ).status_code == 404
    assert client.get("/api/chat/conversations", headers=b).json() == []
    assert client.get(f"/api/chat/history?conversation_id={cid}", headers=b).status_code == 404

    blank = client.patch(f"/api/chat/conversations/{cid}", headers=a, json={"title": "   "})
    assert blank.status_code == 422


def test_first_user_message_auto_titles_and_history_is_per_conversation(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client, "自动标题")
    fake = FakeLLM(["好的，已安排。", "今晚吃番茄炒蛋。", "继续这一条对话。"])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)

    c1 = client.post("/api/chat/conversations", headers=headers).json()["id"]
    first_text = "早餐吃燕麦粥和鸡蛋加一杯牛奶会不会太清淡，午餐想吃点什么呢"
    r1 = client.post("/api/chat", headers=headers, json={"message": first_text, "conversation_id": c1})
    e1 = _sse_events(r1)
    final = next(e for e in e1 if e["type"] == "final")
    expected = conversation_service.make_conversation_title(first_text)
    assert len(expected) <= 19 and expected.endswith("…")
    assert final["conversation_id"] == c1 and final["conversation_title"] == expected
    listed = client.get("/api/chat/conversations", headers=headers).json()
    assert listed[0]["title"] == expected and listed[0]["title_is_auto"] is True

    c2 = client.post("/api/chat/conversations", headers=headers).json()["id"]
    r2 = client.post("/api/chat", headers=headers, json={"message": "今晚吃什么", "conversation_id": c2})
    _sse_events(r2)
    listed = client.get("/api/chat/conversations", headers=headers).json()
    assert [row["id"] for row in listed][:2] == [c2, c1]
    assert next(row for row in listed if row["id"] == c2)["title"] == "今晚吃什么"

    # Histories are isolated; no-conversation-id returns the most recently updated conversation.
    hist1 = client.get(f"/api/chat/history?conversation_id={c1}", headers=headers).json()
    hist2 = client.get(f"/api/chat/history?conversation_id={c2}", headers=headers).json()
    assert [m["content"] for m in hist1] == [first_text, "好的，已安排。"]
    assert [m["content"] for m in hist2] == ["今晚吃什么", "今晚吃番茄炒蛋。"]
    assert all(m["conversation_id"] == c1 for m in hist1)
    assert all(m["conversation_id"] == c2 for m in hist2)
    assert [m["content"] for m in client.get("/api/chat/history", headers=headers).json()] == [
        "今晚吃什么", "今晚吃番茄炒蛋。"
    ]

    # Manual rename wins; further messages must not overwrite it with auto title.
    client.patch(f"/api/chat/conversations/{c1}", headers=headers, json={"title": "我的减脂周计划"})
    r3 = client.post("/api/chat", headers=headers, json={"message": "继续", "conversation_id": c1})
    _sse_events(r3)
    listed = client.get("/api/chat/conversations", headers=headers).json()
    renamed = next(row for row in listed if row["id"] == c1)
    assert renamed["title"] == "我的减脂周计划" and renamed["title_is_auto"] is False
    assert [m["content"] for m in client.get(f"/api/chat/history?conversation_id={c1}", headers=headers).json()] == [
        first_text, "好的，已安排。", "继续", "继续这一条对话。"
    ]


def test_legacy_chat_without_conversation_id_continues_latest_and_titles_it(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client, "旧接口")
    fake = FakeLLM(["第一答", "第二答"])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)

    first = _sse_events(client.post("/api/chat", headers=headers, json={"message": "今天吃点什么"}))
    final = next(e for e in first if e["type"] == "final")
    cid = final["conversation_id"]
    assert cid
    _sse_events(client.post("/api/chat", headers=headers, json={"message": "再推荐一道"}))
    histories = client.get("/api/chat/history", headers=headers).json()
    assert [m["content"] for m in histories] == ["今天吃点什么", "第一答", "再推荐一道", "第二答"]
    listed = client.get("/api/chat/conversations", headers=headers).json()
    assert len(listed) == 1 and listed[0]["id"] == cid
    assert listed[0]["title"] == "今天吃点什么"


def test_backfill_legacy_messages_creates_one_conversation_per_user(ctx) -> None:
    _, engine = ctx
    with Session(engine) as session:
        user = User(username="旧历史", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        session.add_all([
            ChatMessage(user_id=user.id or 0, role="user", content="旧问题一"),
            ChatMessage(user_id=user.id or 0, role="assistant", content="旧回答"),
            ChatMessage(user_id=user.id or 0, role="user", content="旧问题二"),
        ])
        session.commit()
    assert conversation_service.backfill_legacy_conversations(engine) == 1
    with Session(engine) as session:
        conversations = list(session.exec(select(Conversation)).all())
        messages = list(session.exec(select(ChatMessage)).all())
        assert len(conversations) == 1
        assert conversations[0].title == "旧问题一"
        assert all(m.conversation_id == conversations[0].id for m in messages)
    # idempotent: no orphan messages left
    assert conversation_service.backfill_legacy_conversations(engine) == 0


def test_export_and_delete_include_conversations(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client, "导出删除")
    fake = FakeLLM(["你好"])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)
    cid = client.post("/api/chat/conversations", headers=headers).json()["id"]
    _sse_events(client.post("/api/chat", headers=headers, json={"message": "导出测试", "conversation_id": cid}))
    exported = client.get("/api/me/export", headers=headers).json()
    assert any(c["id"] == cid and c["title"] == "导出测试" for c in exported["conversations"])

    deleted = client.request("DELETE", "/api/me", headers=headers, json={"password": "secret123"})
    assert deleted.status_code == 204
    with Session(ctx[1]) as session:
        assert session.exec(select(Conversation)).all() == []
        assert session.exec(select(ChatMessage)).all() == []


def test_sidebar_conversation_list_is_below_function_links() -> None:
    html = TestClient(app).get("/ui").text
    favorites = html.index('href="/ui/favorites"')
    conversations = html.index('id="conversationNav"')
    assert favorites < conversations
    assert conversations < html.index("</nav>", conversations)
