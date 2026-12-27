"""运动场景记忆：未选择给双方案，已选择只给对应场景，末尾始终再次引导。"""

import copy
from collections.abc import Generator
from datetime import date

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session, init_db
from app.main import app
from app.models import User
from app.services.agent import fallback_chat, run_agent, system_prompt
from app.services.exercise_engine import (
    SCENE_PROMPT,
    load_exercises,
    normalize_scene,
    recommend_scene_plans,
)
from app.services.fitness_advice import build_daily_advice
from app.services.llm import ToolCall
from app.services.tools import TOOLS, execute_tool


def _session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _user(session: Session, *, goal: str = "gain_muscle") -> User:
    user = User(username="场景测试", password_hash="x", goal=goal)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _body_without_prompt(text: str) -> str:
    return text.rsplit(SCENE_PROMPT, 1)[0]


def test_scene_plans_dual_home_and_gym_then_single_from_memory() -> None:
    rows = load_exercises()
    both = recommend_scene_plans(rows, "gain_muscle", limit=3)
    assert both["scene"] is None
    assert both["scene_choice_required"] is True
    assert both["scene_prompt"] == SCENE_PROMPT
    assert [plan["scene"] for plan in both["plans"]] == ["home", "gym"]
    assert [plan["scene_label"] for plan in both["plans"]] == ["居家健身", "健身房健身"]
    assert all(ex["equipment"] == "none" for ex in both["plans"][0]["exercises"])
    assert all(ex["equipment"] != "none" for ex in both["plans"][1]["exercises"])
    assert both["exercises"] == both["plans"][0]["exercises"]

    home = recommend_scene_plans(rows, "gain_muscle", scene="居家健身", limit=3)
    assert home["scene"] == "home"
    assert home["scene_choice_required"] is False
    assert [plan["scene"] for plan in home["plans"]] == ["home"]
    assert all(ex["equipment"] == "none" for ex in home["exercises"])

    gym = recommend_scene_plans(rows, "gain_muscle", scene="gym", limit=3)
    assert gym["scene"] == "gym"
    assert [plan["scene"] for plan in gym["plans"]] == ["gym"]
    assert all(ex["equipment"] != "none" for ex in gym["exercises"])
    assert normalize_scene("HOME") == "home"
    with pytest.raises(ValueError):
        normalize_scene("公园")


def test_daily_advice_has_two_plans_until_scene_is_saved() -> None:
    thursday = date(2026, 12, 17)
    both = build_daily_advice("gain_muscle", on=thursday)
    assert both["scene"] is None
    assert [plan["scene"] for plan in both["plans"]] == ["home", "gym"]
    assert all(ex["equipment"] == "none" for ex in both["plans"][0]["workout"])
    assert all(ex["equipment"] != "none" for ex in both["plans"][1]["workout"])
    assert both["scene_prompt"] == SCENE_PROMPT

    gym = build_daily_advice("gain_muscle", on=thursday, scene="gym")
    assert gym["scene"] == "gym"
    assert [plan["scene"] for plan in gym["plans"]] == ["gym"]
    assert all(ex["equipment"] != "none" for ex in gym["workout"])


@pytest.fixture()
def client_ctx():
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


def test_api_uses_saved_scene_for_exercises_and_daily_advice(client_ctx) -> None:
    client, engine = client_ctx
    registered = client.post(
        "/api/auth/register", json={"username": "场景接口", "password": "secret123"}
    ).json()
    headers = {"Authorization": "Bearer " + registered["access_token"]}
    params = {"goal": "gain_muscle", "limit": 3}
    before = client.get("/api/fitness/exercises", params=params, headers=headers).json()
    assert [plan["scene"] for plan in before["plans"]] == ["home", "gym"]
    day_params = {"goal": "gain_muscle", "date": "2026-12-17"}
    day_before = client.get("/api/fitness/daily-advice", params=day_params, headers=headers).json()
    assert [plan["scene"] for plan in day_before["plans"]] == ["home", "gym"]

    with Session(engine) as session:
        user = session.get(User, registered["user"]["id"])
        user.fitness_scene = "home"
        session.add(user)
        session.commit()
    after = client.get("/api/fitness/exercises", params=params, headers=headers).json()
    assert after["scene"] == "home"
    assert [plan["scene"] for plan in after["plans"]] == ["home"]
    day_after = client.get("/api/fitness/daily-advice", params=day_params, headers=headers).json()
    assert [plan["scene"] for plan in day_after["plans"]] == ["home"]
    assert day_after["scene_choice_required"] is False
    assert day_after["scene_prompt"] == SCENE_PROMPT


def test_set_fitness_scene_tool_persists_and_changes_plans() -> None:
    session = _session()
    user = _user(session)
    first = execute_tool(
        "get_fitness_advice", {"mode": "exercises", "limit": 2},
        current_user=user, session=session,
    )
    assert [plan["scene"] for plan in first["plans"]] == ["home", "gym"]
    saved = execute_tool(
        "set_fitness_scene", {"scene": "居家健身"}, current_user=user, session=session
    )
    assert saved["scene"] == "home"
    assert saved["scene_label"] == "居家健身"
    assert user.fitness_scene == "home"
    home = execute_tool(
        "get_fitness_advice", {"mode": "exercises", "limit": 2},
        current_user=user, session=session,
    )
    assert [plan["scene"] for plan in home["plans"]] == ["home"]
    daily = execute_tool(
        "get_fitness_advice", {"mode": "daily", "date": "2026-12-17"},
        current_user=user, session=session,
    )
    assert [plan["scene"] for plan in daily["plans"]] == ["home"]
    assert daily["scene_prompt"] == SCENE_PROMPT
    assert "error" in execute_tool(
        "set_fitness_scene", {"scene": "公园"}, current_user=user, session=session
    )
    assert any(tool["function"]["name"] == "set_fitness_scene" for tool in TOOLS)


def test_fallback_recalls_scene_and_always_prompts_again() -> None:
    session = _session()
    user = _user(session)
    first = fallback_chat("我在增肌，今天练什么？", current_user=user, session=session)
    assert "【居家健身】" in first["text"]
    assert "【健身房健身】" in first["text"]
    assert first["text"].rstrip().endswith(SCENE_PROMPT)
    assert user.fitness_scene is None

    chosen = fallback_chat("居家健身", current_user=user, session=session)
    assert user.fitness_scene == "home"
    body = _body_without_prompt(chosen["text"])
    assert "【居家健身】" in body
    assert "【健身房健身】" not in body
    assert chosen["text"].rstrip().endswith(SCENE_PROMPT)

    again = fallback_chat("今天练什么？", current_user=user, session=session)
    again_body = _body_without_prompt(again["text"])
    assert "【居家健身】" in again_body
    assert "【健身房健身】" not in again_body

    switched = fallback_chat("我选健身房健身", current_user=user, session=session)
    assert user.fitness_scene == "gym"
    switched_body = _body_without_prompt(switched["text"])
    assert "【健身房健身】" in switched_body
    assert "【居家健身】" not in switched_body
    assert switched["text"].rstrip().endswith(SCENE_PROMPT)

    daily = fallback_chat("给我今天的健身建议", current_user=user, session=session)
    daily_body = _body_without_prompt(daily["text"])
    assert "【健身房健身】" in daily_body
    assert "【居家健身】" not in daily_body
    assert daily["text"].rstrip().endswith(SCENE_PROMPT)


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
        self.calls = []

    def stream_chat(self, messages, tools=None, **options):
        self.calls.append(copy.deepcopy(messages))
        return self.responses.pop(0)


async def _collect(agen):
    return [event async for event in agen]


def test_agent_appends_scene_prompt_after_exercise_tool() -> None:
    session = _session()
    user = _user(session)
    llm = FakeLLM([
        FakeStream([], "tool_calls", [ToolCall("c1", "get_fitness_advice", '{"mode": "exercises", "limit": 2}')]),
        FakeStream(["给你安排好了。"]),
    ])
    events = anyio.run(
        lambda: _collect(run_agent("我在增肌，今天练什么？", current_user=user, session=session, client=llm))
    )
    text = "".join(event.get("text", "") for event in events if event["type"] == "text")
    assert text.rstrip().endswith(SCENE_PROMPT)
    assert events[-1]["type"] == "done"
    assert SCENE_PROMPT in system_prompt()
    assert any(tool["function"]["name"] == "set_fitness_scene" for tool in TOOLS)

    # If the model already ends with the exact prompt, the agent must not duplicate it.
    llm.calls.clear()
    already = FakeLLM([
        FakeStream([], "tool_calls", [ToolCall("c1", "get_fitness_advice", '{"mode": "exercises", "limit": 2}')]),
        FakeStream(["给你安排好了。\n" + SCENE_PROMPT]),
    ])
    events = anyio.run(
        lambda: _collect(run_agent("我在增肌，今天练什么？", current_user=user, session=session, client=already))
    )
    text = "".join(event.get("text", "") for event in events if event["type"] == "text")
    assert text.count(SCENE_PROMPT) == 1


def test_sqlite_migration_adds_fitness_scene(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old-scene.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            'CREATE TABLE "user" (id INTEGER PRIMARY KEY, username VARCHAR NOT NULL, '
            "password_hash VARCHAR NOT NULL, goal VARCHAR)"
        )
        conn.exec_driver_sql(
            'INSERT INTO "user" (id, username, password_hash, goal) '
            "VALUES (1, 'old', 'x', 'gain_muscle')"
        )
    init_db(engine)
    with engine.connect() as conn:
        columns = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(user)")]
        assert "fitness_scene" in columns
