"""本地快答：常见对话不调用云端模型，完整回答并控制在 1 秒内。"""

from __future__ import annotations

import json
import time
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import Settings, settings
from app.database import get_session
from app.main import app
from app.models import FoodNutrition, Recipe, User
from app.services import agent as agent_module
from app.services import food_nutrition as food_nutrition_service
from app.services.chat_jobs import _recipe_actions
from app.services.food_nutrition import seed_food_nutrition
from app.services.local_chat import local_chat_answer
from data.seed import seed_recipes


class _FailIfCalledLLM:
    def __init__(self) -> None:
        raise AssertionError("本地快答不应实例化云端模型客户端")


class _CloudStream:
    def __init__(self) -> None:
        self.finish_reason = "stop"
        self.tool_calls = []

    async def __aiter__(self):
        yield "这是云端模型对开放问题的完整回答。"


class _CloudLLM:
    def __init__(self) -> None:
        self.closed = False

    def stream_chat(self, messages, tools=None, **options):
        return _CloudStream()

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture()
def local_ctx(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    monkeypatch.setattr(settings, "chat_fast_path", True)
    monkeypatch.setattr(settings, "chat_local_only", False)
    monkeypatch.setattr(agent_module, "LLMClient", _FailIfCalledLLM)
    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, name: str = "本地快答用户") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": name, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _sse_events(response) -> list[dict]:
    assert response.headers["content-type"].startswith("text/event-stream")
    lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
    assert lines and lines[-1] == "data: [DONE]"
    return [json.loads(line[6:]) for line in lines if line != "data: [DONE]"]


def _ask(client: TestClient, headers: dict[str, str], message: str) -> tuple[float, list[dict]]:
    started = time.perf_counter()
    response = client.post("/api/chat", headers=headers, json={"message": message})
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    return elapsed, _sse_events(response)


def test_hybrid_fast_path_completes_common_answers_within_one_second(local_ctx) -> None:
    client, _engine = local_ctx
    headers = _register(client)
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    assert client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle",
            "fitness_goals": ["gain_muscle"], "allergens": ["花生"],
            "dietary_restrictions": ["不吃牛肉"],
        },
    ).status_code == 200

    prompts = (
        "你好",
        "我该吃什么",
        "推荐几道高蛋白的家常菜",
        "帮我规划明天三餐",
        "帮我规划下周的三餐",
        "今天还能吃多少",
        "100克鸡胸肉有多少蛋白质",
        "番茄炒蛋怎么做",
    )
    for message in prompts:
        elapsed, events = _ask(client, headers, message)
        final = next((event for event in events if event["type"] == "final"), None)
        assert final is not None, (message, [event.get("type") for event in events])
        assert final["engine"] == "local", message
        assert final["content"], message
        assert not any(event["type"] == "error" for event in events), message
        assert elapsed < 1.0, (message, round(elapsed, 3))

    final = next(
        event for event in _ask(client, headers, "帮我规划下周的三餐")[1]
        if event["type"] == "final"
    )
    assert final["meal_plan"] is not None
    assert final["meal_plan"]["scope"] == "week"


def test_local_chat_answers_profile_and_case_only_in_their_mode(local_ctx) -> None:
    client, engine = local_ctx
    headers = _register(client, "模式快答用户")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    assert client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "female", "age": 30, "height_cm": 165, "weight_kg": 60,
            "activity_level": "moderate", "goal": "lose_fat",
            "fitness_goals": ["lose_fat"], "allergens": ["虾"],
        },
    ).status_code == 200
    assert client.post(
        "/api/medical/chronic-tags",
        headers=headers,
        json={"tags": ["hypertension"], "medical_notes": "医生建议少盐"},
    ).status_code == 403
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    assert client.post(
        "/api/medical/chronic-tags",
        headers=headers,
        json={"tags": ["hypertension"], "medical_notes": "医生建议少盐"},
    ).status_code == 200

    with Session(engine) as session:
        user = session.get(User, 1)
        assert user is not None
        fitness = local_chat_answer("我的健身档案", current_user=user, session=session)
        assert fitness["handled"] is True
        assert "不能查看或保存健身档案" in fitness["text"]
        case = local_chat_answer("我的病例", current_user=user, session=session)
        assert case["intent"] == "case"
        assert "医生建议少盐" in case["text"]

        # 本地快答里“我有高血压”在医疗对话中会落到已有的慢病标签设置逻辑。
        set_tags = local_chat_answer("我有高血压", current_user=user, session=session)
        assert set_tags["handled"] is True
        assert "已设置慢病标签" in set_tags["text"]


def test_open_question_stays_unhandled_for_cloud_fallback(local_ctx, monkeypatch) -> None:
    client, _engine = local_ctx
    headers = _register(client, "云端兜底用户")

    # 单元层面确认：开放问题本地不接管，留给 run_agent 的云端链路。
    with Session(local_ctx[1]) as session:
        user = session.get(User, 1)
        assert user is not None
        result = local_chat_answer("给我讲一个关于饮食的小故事", current_user=user, session=session)
        assert result["handled"] is False

    # 混合模式：本地答不了就交给云端，云端回答仍能正常返回。
    monkeypatch.setattr(agent_module, "LLMClient", _CloudLLM)
    response = client.post(
        "/api/chat", headers=headers, json={"message": "给我讲一个关于饮食的小故事"}
    )
    assert response.status_code == 200, response.text
    events = _sse_events(response)
    final = next(event for event in events if event["type"] == "final")
    assert final["engine"] == "llm"
    assert "云端模型" in final["content"]

    # 纯本地模式不会调用云端：LLMClient 被替换成“一调用就失败”，仍能给出完整帮助回答。
    monkeypatch.setattr(agent_module, "LLMClient", _FailIfCalledLLM)
    monkeypatch.setattr(settings, "chat_local_only", True)
    started = time.perf_counter()
    response = client.post("/api/chat", headers=headers, json={"message": "给我讲一个关于饮食的小故事"})
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    events = _sse_events(response)
    final = next(event for event in events if event["type"] == "final")
    assert final["engine"] == "local"
    assert "本地" in final["content"]
    assert elapsed < 1.0


def test_defaults_keep_cloud_available_and_exercises_local_tools() -> None:
    assert Settings.model_fields["chat_fast_path"].default is True
    assert Settings.model_fields["chat_local_only"].default is False


def test_fast_answers_without_default_recipe_or_nutrition_seed(local_ctx, monkeypatch) -> None:
    client, engine = local_ctx
    monkeypatch.setattr(food_nutrition_service, "seed_food_nutrition", lambda session: 0)
    with Session(engine) as session:
        session.exec(delete(Recipe))
        session.exec(delete(FoodNutrition))
        session.commit()
    headers = _register(client, "空数据快答用户")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    assert client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle",
            "fitness_goals": ["gain_muscle"],
        },
    ).status_code == 200

    elapsed, events = _ask(client, headers, "推荐几道高蛋白的家常菜")
    final = next(event for event in events if event["type"] == "final")
    assert final["engine"] == "local"
    assert "你的菜谱库还没有菜" in final["content"]
    assert "kcal" in final["content"]
    assert elapsed < 1.0

    elapsed, events = _ask(client, headers, "100克鸡胸肉有多少蛋白质")
    final = next(event for event in events if event["type"] == "final")
    assert final["engine"] == "local"
    assert "没有找到" in final["content"]
    assert elapsed < 1.0


def test_recommendation_actions_reach_sse_history_and_frontend(local_ctx) -> None:
    client, _engine = local_ctx
    headers = _register(client, "看做法按钮用户")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    assert client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle",
            "fitness_goals": ["gain_muscle"], "allergens": ["花生"],
            "dietary_restrictions": ["不吃牛肉"],
        },
    ).status_code == 200

    _elapsed, events = _ask(client, headers, "推荐几道高蛋白的家常菜")
    final = next(event for event in events if event["type"] == "final")
    actions = final["recommendations"]
    assert actions
    assert all(isinstance(item["id"], int) and item["id"] > 0 for item in actions)
    assert all(item["title"] for item in actions)

    history = client.get("/api/chat/history", headers=headers).json()
    assistant = [row for row in history if row["role"] == "assistant"]
    assert assistant and assistant[-1]["recommendations"] == actions

    js = client.get("/static/chat.js").text
    css = client.get("/static/chat.css").text
    assert 'link.className = "message-recipe-action"' in js
    assert 'link.href = "/ui/recipe/"' in js
    assert "看做法 · " in js
    assert 'renderRecipeActions(bubble, data.recommendations)' in js
    assert 'renderRecipeActions(bubble, row.recommendations)' in js
    assert ".message-recipe-actions" in css


def test_recipe_action_normalizer_handles_tool_and_image_shapes() -> None:
    assert _recipe_actions([
        {"recipe": {"id": 7, "title": "番茄炒蛋"}},
        {"recipe_id": 8, "title": "清蒸鱼"},
        {"id": 7, "title": "重复项"},
        {"id": 0, "title": "无效ID"},
        {"title": "没有ID"},
    ]) == [
        {"id": 7, "title": "番茄炒蛋"},
        {"id": 8, "title": "清蒸鱼"},
    ]
