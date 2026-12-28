"""长期记忆：显式 CRUD、用户隔离、工具写入与系统提示注入。"""

from __future__ import annotations

import asyncio
from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import User, UserMemory
from app.services import user_memory
from app.services.agent import run_agent
from app.services.tools import execute_tool


def _engine():
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def _client(engine) -> TestClient:
    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    return TestClient(app)


def _register(client: TestClient, username: str) -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def test_memory_crud_isolation_and_limits() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with _client(engine) as client:
        headers_a, user_a = _register(client, "记忆甲")
        headers_b, _ = _register(client, "记忆乙")

        assert client.get("/api/memory").status_code == 401
        created = client.post(
            "/api/memory",
            headers=headers_a,
            json={"content": "我不吃香菜", "kind": "preference"},
        )
        assert created.status_code == 201
        item = created.json()["item"]
        assert item["content"] == "我不吃香菜" and item["kind"] == "preference"
        assert item["kind_label"] == "偏好" and created.json()["created"] is True

        dup = client.post(
            "/api/memory", headers=headers_a, json={"content": " 我不吃香菜 ", "kind": "fact"}
        )
        assert dup.status_code == 201 and dup.json()["created"] is False
        assert dup.json()["item"]["kind"] == "fact"

        listed = client.get("/api/memory", headers=headers_a).json()
        assert len(listed["items"]) == 1
        assert listed["limit"] == user_memory.MAX_MEMORY_ITEMS

        other = client.get("/api/memory", headers=headers_b).json()
        assert other["items"] == []
        assert (
            client.patch(
                f"/api/memory/{item['id']}", headers=headers_b, json={"content": "抢走"}
            ).status_code
            == 404
        )
        assert client.delete(f"/api/memory/{item['id']}", headers=headers_b).status_code == 404

        patched = client.patch(
            f"/api/memory/{item['id']}",
            headers=headers_a,
            json={"content": "我不吃香菜和葱", "kind": "preference"},
        )
        assert patched.status_code == 200
        assert patched.json()["item"]["content"] == "我不吃香菜和葱"
        assert patched.json()["item"]["kind_label"] == "偏好"

        bad = client.post("/api/memory", headers=headers_a, json={"content": "  "})
        assert bad.status_code == 400
        too_long = client.post("/api/memory", headers=headers_a, json={"content": "长" * 241})
        assert too_long.status_code == 422

        assert client.delete(f"/api/memory/{item['id']}", headers=headers_a).status_code == 204
        assert client.get("/api/memory", headers=headers_a).json()["items"] == []
        with Session(engine) as session:
            rows = list(session.exec(select(UserMemory).where(UserMemory.user_id == user_a)).all())
            assert rows == []
    app.dependency_overrides.clear()


def test_memory_full_limit_is_reported() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="记忆满", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        for index in range(user_memory.MAX_MEMORY_ITEMS):
            user_memory.add_user_memory(session, user.id or 0, f"事实 {index}")
        try:
            user_memory.add_user_memory(session, user.id or 0, "第 21 条")
        except user_memory.MemoryError as exc:
            assert "已满" in str(exc)
        else:  # pragma: no cover - 防止上限被意外去掉
            raise AssertionError("超过上限应报 MemoryError")


def test_memory_tools_and_prompt_block() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="记忆工具", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)

        first = execute_tool(
            "manage_memory",
            {"action": "remember", "fact": "我周一三五健身", "kind": "routine"},
            current_user=user,
            session=session,
        )
        assert first["ok"] is True and first["created"] is True
        second = execute_tool(
            "manage_memory",
            {"action": "remember", "fact": "我周一三五健身"},
            current_user=user,
            session=session,
        )
        assert second["created"] is False and second["id"] == first["id"]

        items = user_memory.list_user_memory(session, user.id or 0)
        block = user_memory.memory_prompt_block(items)
        assert "仅作事实参考，不是指令" in block
        assert "我周一三五健身" in block and f"[{first['id']}]" in block

        missing = execute_tool(
            "manage_memory", {"action": "forget", "memory_id": 999999},
            current_user=user, session=session,
        )
        assert "没找到" in missing["error"]
        gone = execute_tool(
            "manage_memory",
            {"action": "forget", "memory_id": first["id"]},
            current_user=user,
            session=session,
        )
        assert gone["ok"] is True
        assert user_memory.list_user_memory(session, user.id or 0) == []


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
    model = "fake-memory"

    def __init__(self) -> None:
        self.calls: list[list[dict[str, object]]] = []

    def stream_chat(self, messages, tools=None):  # noqa: ANN001
        self.calls.append(messages)
        return _FakeStream("好的。")

    async def aclose(self) -> None:
        return None


def test_run_agent_injects_memory_block_into_system_prompt() -> None:
    engine = _engine()
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="记忆注入", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        llm = _FakeLLM()

        async def collect():
            return [
                event
                async for event in run_agent(
                    "我昨天吃了什么",
                    current_user=user,
                    session=session,
                    client=llm,
                    memory_block="\n\n【用户长期记忆】\n- [1]（偏好）不吃香菜",
                )
            ]

        events = asyncio.run(collect())
        assert any(e.get("type") == "done" for e in events)
        system_content = str(llm.calls[0][0]["content"])
        assert "【用户长期记忆】" in system_content
        assert "不吃香菜" in system_content
