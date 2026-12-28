"""聊天 → 周餐预编排 → SSE → 持久化 → 历史回放的完整链路。"""

from __future__ import annotations

import copy
import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.services import agent as agent_module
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
        self.tool_names: list[list[str]] = []
        self.closed = False

    def stream_chat(self, messages, tools=None, **options):
        self.calls.append(copy.deepcopy(messages))
        self.tool_names.append(
            [tool["function"]["name"] for tool in (tools or []) if "function" in tool]
        )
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


def _headers(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _events(response) -> list[dict]:
    lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
    assert lines[-1] == "data: [DONE]"
    return [json.loads(line[6:]) for line in lines if line != "data: [DONE]"]


def test_week_plan_sse_persists_meal_plan_and_history_returns_it(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers = _headers(client, "周餐用户")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    saved = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male",
            "age": 25,
            "height_cm": 175,
            "weight_kg": 70,
            "activity_level": "moderate",
            "goal": "maintain",
        },
    )
    assert saved.status_code == 200, saved.text
    fake = FakeLLM([FakeStream(["已按参考画像为你生成下周餐单，详情见下方卡片。"], "stop")])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)

    response = client.post(
        "/api/chat", headers=headers, json={"message": "帮我规划下周三餐"}
    )
    assert response.status_code == 200
    events = _events(response)
    assert events[0]["type"] == "tool_call"
    assert events[0]["name"] == "build_meal_plan"
    assert events[0]["summary"] == "生成 7 天餐单"
    final = next(event for event in events if event["type"] == "final")
    assert final["engine"] == "planner"
    assert "build_meal_plan" in final["tools_used"]
    artifact = final["meal_plan"]
    assert artifact["scope"] == "week"
    assert len(artifact["days"]) == 7
    assert "reference_profile" not in artifact
    assert len(artifact["days"][0]["meals"]) == 7
    assert "reference_profile_note" not in artifact
    assert "需要我按这份餐单整理采购清单吗？" in final["content"]

    history = client.get("/api/chat/history", headers=headers).json()
    assert [row["role"] for row in history] == ["user", "assistant"]
    assert history[0]["meal_plan"] is None
    assert history[1]["meal_plan"]["scope"] == "week"
    assert len(history[1]["meal_plan"]["days"]) == 7
    assert artifact["start_date"] in history[1]["content"]
    assert artifact["end_date"] in history[1]["content"]

    # 周餐单直接由确定性文本 + 卡片回答，不调用模型，避免误读日期或编菜。
    assert len(fake.calls) == 0
    assert fake.closed is True
