"""除生图/识图外的其他常见入口：本地快答、首页建议与制定菜谱也控制在 1 秒内。"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import Recipe, User
from app.routers import recipes as recipes_router
from app.services import home_suggestions as hs
from app.services import tools as tools_module
from app.services.fitness_plan import build_weekly_meal_plan, clear_meal_plan_cache
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes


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
        seed_food_nutrition(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, name: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": name, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_home_suggestions_fast_path_returns_rule_base_without_waiting_for_model(
    ctx, monkeypatch
) -> None:
    client, engine = ctx
    headers = _register(client, "首页快答用户")
    monkeypatch.setattr(settings, "home_suggestions_ai_enabled", True)
    monkeypatch.setattr(settings, "home_suggestions_fast_path", True)
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    scheduled: list[tuple[object, int]] = []
    monkeypatch.setattr(
        hs,
        "_schedule_home_suggestions_refresh",
        lambda bind, user_id: scheduled.append((bind, user_id)),
    )
    hs._SUGGESTION_CACHE.clear()
    started = time.perf_counter()
    response = client.get("/api/chat/suggestions", headers=headers)
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    data = response.json()
    assert data.get("ai_generated") is not True
    assert data["suggestions"]
    assert scheduled
    assert elapsed < 1.0


def test_recipe_generate_uses_local_complete_draft_under_one_second(ctx, monkeypatch) -> None:
    client, _engine = ctx
    headers = _register(client, "菜谱快答用户")
    monkeypatch.setattr(settings, "recipe_generate_fast_path", True)

    def _must_not_call(*_args, **_kwargs):
        raise AssertionError("本地快答不应联网检索或调用模型")

    monkeypatch.setattr(recipes_router, "search_recipe_references", _must_not_call)
    monkeypatch.setattr(recipes_router, "generate_recipe_draft", _must_not_call)
    started = time.perf_counter()
    response = client.post(
        "/api/recipes/generate",
        headers=headers,
        json={"ingredients": ["鸡胸肉", "西兰花"], "extra_ingredients": ["番茄"]},
    )
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    draft = response.json()
    assert elapsed < 1.0
    assert "鸡胸肉" in draft["title"]
    assert len(draft["ingredients"]) >= 2
    assert len(draft["steps"]) >= 3
    assert "本地" in draft["research_note"]
    assert len(draft["steps"]) <= 30
    assert draft["calories_kcal"] > 0
    assert draft["protein_g"] > 0
    assert "本地营养库" in draft["nutrition_notes"] or "未估算" in draft["nutrition_notes"]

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
        },
    ).status_code == 200
    conflict = client.post(
        "/api/recipes/generate",
        headers=headers,
        json={"ingredients": ["花生", "鸡胸肉"]},
    )
    assert conflict.status_code == 400, conflict.text
    assert "冲突" in conflict.json()["detail"]


def test_recipe_tool_also_uses_local_fast_path(ctx, monkeypatch) -> None:
    client, engine = ctx
    _register(client, "菜谱工具快答")
    monkeypatch.setattr(settings, "recipe_generate_fast_path", True)

    def _must_not_call(*_args, **_kwargs):
        raise AssertionError("菜谱工具本地快答不应联网或调用模型")

    monkeypatch.setattr(tools_module, "search_recipe_references", _must_not_call)
    monkeypatch.setattr(tools_module, "generate_recipe_draft", _must_not_call)
    with Session(engine) as session:
        user = session.exec(select(User)).one()
        generated = tools_module.generate_recipe(
            current_user=user,
            session=session,
            ingredients=["鸡胸肉", "西兰花"],
        )
    assert generated["saved"] is False
    assert "鸡胸肉" in generated["draft"]["title"]
    assert "本地" in generated["draft"]["research_note"]


def test_home_suggestions_background_refresh_populates_cache(ctx, monkeypatch) -> None:
    client, engine = ctx
    _register(client, "首页后台用户")
    monkeypatch.setattr(settings, "home_suggestions_ai_enabled", True)
    monkeypatch.setattr(settings, "home_suggestions_fast_path", True)
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(
        hs, "reserve_ai_token_budget", lambda *_a, **_k: {"reservation_id": 1}
    )

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(hs, "release_ai_reservation_async", noop)
    monkeypatch.setattr(hs, "record_ai_usage_async", noop)

    class FakeLLM:
        model = "fake-home"
        last_usage = {"prompt_tokens": 10, "completion_tokens": 20}

        def __init__(self, **_kwargs):
            pass

        async def complete(self, messages, **kwargs):
            return json.dumps({
                "suggestions": [
                    {"label": "清淡晚餐", "prompt": "推荐清淡晚餐", "icon": "bowl"},
                    {"label": "高蛋白午餐", "prompt": "推荐高蛋白午餐", "icon": "leaf"},
                    {"label": "来道新菜", "prompt": "推荐一道新菜", "icon": "bowl"},
                ],
                "plan_suggestions": [
                    {"label": "安排三餐", "prompt": "安排今天的三餐", "icon": "bowl"},
                    {"label": "列采购清单", "prompt": "帮我列采购清单", "icon": "bookmark"},
                    {"label": "减脂怎么吃", "prompt": "减脂怎么吃", "icon": "leaf"},
                ],
                "rotating_copy": ["首页后台刷新完成。", "今天也要好好吃饭。"],
                "broadcast": "首页建议已更新。",
            }, ensure_ascii=False)

        async def aclose(self) -> None:
            pass

    monkeypatch.setattr(hs, "LLMClient", FakeLLM)
    hs._SUGGESTION_CACHE.clear()
    hs._REFRESHING.clear()

    async def run():
        with Session(engine) as session:
            user = session.exec(select(User)).one()
            first = await hs.build_home_suggestions_ai(session, user)
            assert first.get("ai_generated") is not True
            tasks = list(hs._REFRESH_TASKS)
            assert tasks
            await asyncio.gather(*tasks)
            second = await hs.build_home_suggestions_ai(session, user)
            assert second["ai_generated"] is True
            assert second["suggestions"][0]["label"] == "清淡晚餐"

    asyncio.run(run())
    hs._SUGGESTION_CACHE.clear()
    hs._REFRESHING.clear()


def test_weekly_plan_with_only_a_few_recipes_is_bounded_and_reports_partial() -> None:
    """五道不可达目标的菜不能让周计划穷举到超时；结果仍如实标 partial。"""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    clear_meal_plan_cache()
    try:
        with Session(engine) as session:
            user = User(
                username="少量菜谱周计划", password_hash="x", sex="male", age=25,
                height_cm=175, weight_kg=70, activity_level="moderate", goal="gain_muscle",
                fitness_goals=["gain_muscle"], profile_direction="fitness",
            )
            session.add(user)
            session.commit()
            session.refresh(user)
            for index, protein in enumerate((42, 28, 36, 30, 38)):
                session.add(Recipe(
                    title=f"少量菜谱验证{index}",
                    ingredients=[
                        {"name": "鸡胸肉", "amount": "150", "unit": "g"},
                        {"name": "西兰花", "amount": "150", "unit": "g"},
                    ],
                    steps=["食材洗净切好。", "热锅少油炒熟。", "加入西兰花翻炒出锅。"],
                    time_minutes=20,
                    difficulty="easy",
                    servings=1,
                    calories_kcal=360 + index * 10,
                    protein_g=protein,
                    carbs_g=22,
                    fat_g=14,
                    goal_tags=["gain_muscle"],
                    owner_id=user.id,
                    is_custom=True,
                    source="ai",
                ))
            session.commit()
            started = time.perf_counter()
            week = build_weekly_meal_plan(session, user)
            elapsed = time.perf_counter() - started
        assert len(week["days"]) == 7
        assert week["overall_status"] == "partial"
        assert elapsed < 1.0, round(elapsed, 3)
    finally:
        clear_meal_plan_cache()
        engine.dispose()
