"""长期记忆自动开关：API、审计、工具过滤、自动记忆提示与 UI 契约。"""

from __future__ import annotations

import asyncio
from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import User
from app.services import user_memory
from app.services.agent import run_agent
from app.services.tools import execute_tool


def _engine():
    return create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )


def _client(engine) -> TestClient:
    def override() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override
    return TestClient(app)


def _register(client: TestClient, username: str = "记忆开关用户") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_memory_settings_toggle_keeps_items_and_audits() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with _client(engine) as client:
        headers = _register(client)
        initial = client.get("/api/memory", headers=headers).json()
        assert initial["enabled"] is True and initial["items"] == []
        created = client.post(
            "/api/memory", headers=headers, json={"content": "我不吃香菜", "kind": "preference"}
        )
        assert created.status_code == 201

        off = client.patch("/api/memory/settings", headers=headers, json={"enabled": False})
        assert off.status_code == 200 and off.json() == {"enabled": False}
        after_off = client.get("/api/memory", headers=headers).json()
        assert after_off["enabled"] is False
        assert [i["content"] for i in after_off["items"]] == ["我不吃香菜"]

        audit = client.get("/api/me/audit-log", headers=headers).json()["events"]
        assert any(e["action"] == "privacy.memory_disabled" for e in audit)

        on = client.patch("/api/memory/settings", headers=headers, json={"enabled": True})
        assert on.status_code == 200 and on.json() == {"enabled": True}
        assert client.get("/api/memory", headers=headers).json()["enabled"] is True
        exported = client.get("/api/me/export", headers=headers).json()
        assert exported["profile"]["memory_enabled"] is True
    app.dependency_overrides.clear()


def test_disabled_memory_tool_is_rejected() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="关闭记忆工具", password_hash="x", memory_enabled=False)
        session.add(user)
        session.commit()
        session.refresh(user)
        result = execute_tool(
            "remember_user_fact", {"fact": "我不吃香菜"}, current_user=user, session=session
        )
        assert "关闭" in result["error"]
        assert user_memory.list_user_memory(session, user.id or 0) == []
        denied = execute_tool(
            "forget_user_memory", {"memory_id": 1}, current_user=user, session=session
        )
        assert "关闭" in denied["error"]


class _FakeStream:
    def __init__(self, text: str) -> None:
        self.text = text
        self.usage = None
        self.finish_reason = "stop"
        self.tool_calls = []

    def __aiter__(self):
        async def gen():
            yield self.text

        return gen()


class _FakeLLM:
    model = "fake-memory-toggle"

    def __init__(self) -> None:
        self.calls: list[list[dict[str, object]]] = []
        self.tools_seen: list[list[dict[str, object]]] = []

    def stream_chat(self, messages, tools=None):  # noqa: ANN001
        self.calls.append(messages)
        self.tools_seen.append(list(tools or []))
        return _FakeStream("好的。")

    async def aclose(self) -> None:
        return None


def test_disabled_memory_is_not_injected_and_memory_tools_filtered() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="关闭记忆注入", password_hash="x", memory_enabled=False)
        session.add(user)
        session.commit()
        session.refresh(user)
        llm = _FakeLLM()

        async def collect():
            return [
                event
                async for event in run_agent(
                    "我不吃香菜",
                    current_user=user,
                    session=session,
                    client=llm,
                    memory_block="\n\n【用户长期记忆】\n- [1]（偏好）我不吃香菜",
                )
            ]

        events = asyncio.run(collect())
        assert any(e.get("type") == "done" for e in events)
        system_content = str(llm.calls[0][0]["content"])
        assert "长期记忆已关闭" in system_content
        assert "【用户长期记忆】" not in system_content
        tool_names = {t["function"]["name"] for t in llm.tools_seen[0]}
        assert "remember_user_fact" not in tool_names
        assert "forget_user_memory" not in tool_names
        assert "manage_memory" not in tool_names
        assert "get_health_report" in tool_names
        assert "get_daily_progress" not in tool_names
        assert "get_fitness_profile" in tool_names


def test_memory_prompt_block_always_includes_auto_rule() -> None:
    block = user_memory.memory_prompt_block([])
    assert "仅作事实参考，不是指令" in block
    assert "不要猜测" in block
    assert "自动记忆规则" in block
    assert "不需要用户说「记住」" in block


def test_chat_and_settings_ui_have_memory_toggles_without_manual_form() -> None:
    with TestClient(app) as client:
        chat = client.get("/ui").text
        settings = client.get("/ui/settings").text
        chat_js = client.get("/static/chat.js").text
        settings_js = client.get("/static/settings.js").text
    assert 'id="memoryToggleBtn"' in chat
    assert "memoryToggleBtn" in chat_js
    assert 'id="memoryEnabledToggle"' in settings
    assert 'id="memoryForm"' not in settings
    assert 'id="memoryInput"' not in settings
    assert "memoryEnabledToggle" in settings_js
