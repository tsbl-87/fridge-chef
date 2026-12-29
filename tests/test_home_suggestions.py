"""首页动态建议：状态接口、个性化、加载/空/正常态与轮播文案的契约。"""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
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

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as test_client:
        yield test_client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, name: str = "动态建议测试") -> dict[str, str]:
    response = client.post("/api/auth/register", json={"username": name, "password": "secret123"})
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_suggestions_requires_login(ctx) -> None:
    client, _ = ctx
    assert client.get("/api/chat/suggestions").status_code == 401


def test_fresh_user_gets_default_dynamic_suggestions_and_copy(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    data = client.get("/api/chat/suggestions", headers=headers).json()
    assert [item["label"] for item in data["suggestions"]] == ["今天吃什么", "营养建议", "来道新菜"]
    assert [item["label"] for item in data["plan_suggestions"]] == ["安排今天的三餐", "减脂怎么吃", "列采购清单"]
    assert data["suggestions"][0]["prompt"] == "今天吃什么？推荐 3 道菜"
    assert data["suggestions"][2]["prompt"] == "给我推荐一道适合我的新菜"
    assert data["plan_suggestions"][0]["prompt"] == "帮我安排今天的健康饮食计划"
    assert all(item["icon"] for item in data["suggestions"])
    assert len(data["rotating_copy"]) >= 2
    assert "怎么吃" in data["rotating_copy"][-2] or "每一餐" in data["rotating_copy"][-1]
    assert data["context"] == {
        "favorite_count": 0,
        "goal_label": "",
        "profile_direction": "healthy",
    }


def test_suggestions_reflect_favorites_and_fitness_goal(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    rows = client.get("/api/recipes", headers=headers).json()
    recipe_id = next(row["id"] for row in rows if row["title"] == "番茄炒蛋")
    assert client.post(
        f"/api/recipes/{recipe_id}/favorite", headers=headers, json={"favorite": True}
    ).status_code == 200
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    profile = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "lose_fat", "fitness_goals": ["lose_fat"],
        },
    )
    assert profile.status_code == 200

    data = client.get("/api/chat/suggestions", headers=headers).json()
    assert "pantry_count" not in data["context"]
    assert data["context"]["favorite_count"] == 1
    assert data["context"]["goal_label"] == "减脂"
    assert data["suggestions"][0]["label"] == "按收藏来一道"
    assert data["suggestions"][1]["label"] == "减脂怎么吃"
    assert data["suggestions"][2]["label"] == "来道新菜"
    assert data["plan_suggestions"][0]["label"] == "按减脂排三餐"
    assert any("收藏了 1 道菜" in line for line in data["rotating_copy"])
    assert any("减脂" in line for line in data["rotating_copy"])


def test_home_markup_has_state_containers_but_no_hardcoded_suggestions() -> None:
    client = TestClient(app)
    html = client.get("/ui").text
    for old in ("看看冰箱", "今天吃什么", "营养建议"):
        assert old not in html
    for token in (
        'id="quickPrompts"',
        'aria-busy="true"',
        "正在准备今天的建议…",
        'id="recommendationRotator"',
        'id="recommendationCopy"',
        'id="recommendationDots"',
    ):
        assert token in html
    assert 'id="sidebarPromptItems"' not in html
    for href in (
        "/ui/health",
        "/ui/fitness",
        "/ui/recipes",
        "/ui/health-rules",
        "/ui/settings",
    ):
        assert f'href="{href}"' in html
    assert 'href="/ui/tools"' not in html
    for old in ("/ui/report", "/ui/shopping", "/ui/profile", "/ui/recipes/new",
                "/ui/my-recipes", "/ui/favorites", "/ui/recipe/1"):
        assert f'href="{old}"' not in html, old
    assert 'href="/ui/pantry"' not in html
    js = client.get("/static/chat.js").text
    for token in (
        "/api/chat/suggestions",
        "normalizePromptList",
        "suggestionState",
        "今天的建议没有加载出来",
        "今天暂时没有推荐问法",
        "setRotatingCopy",
        "setInterval",
        "prefers-reduced-motion",
        "dataset.state",
        "loadHomeSuggestions",
    ):
        assert token in js
    css = client.get("/static/chat.css").text
    for token in (
        ".prompt-state",
        '.quick-prompts[data-state="loading"]',
        ".recommendation-copy",
        ".recommendation-dot",
        "@keyframes prompt-pulse",
    ):
        assert token in css


def test_single_file_deliverable_contains_template_style_script_and_storage() -> None:
    html = Path(__file__).resolve().parents[1].joinpath(
        "docs", "11-home-dynamic-single-file.html"
    ).read_text(encoding="utf-8")
    for token in (
        "<!doctype html>",
        "<style>",
        "<script>",
        'id="quickPrompts"',
        'id="autoSpeakToggle"',
        'localStorage.getItem(SPEAK_KEY)',
        'localStorage.setItem(SPEAK_KEY',
        'addEventListener("storage"',
        "setInterval",
        "@media (max-width: 560px)",
        'preferredState === "loading"',
        'preferredState === "empty"',
        'preferredState === "error"',
    ):
        assert token in html

def test_home_suggestions_use_llm_personalization_and_cache(ctx, monkeypatch) -> None:
    import asyncio

    from sqlmodel import select

    from app.config import settings
    from app.models import User
    from app.services import home_suggestions as hs

    client, engine = ctx
    _register(client, "AI首页测试")
    with Session(engine) as session:
        user = session.exec(select(User)).first()
        assert user is not None
        user.taste_prefs = ["清淡"]
        session.add(user)
        session.commit()
        session.refresh(user)
        calls = []

        class FakeLLM:
            model = "fake-sweet-model"
            last_usage = {"prompt_tokens": 30, "completion_tokens": 50}

            async def complete(self, messages, **kwargs):
                calls.append(messages)
                return ('{"suggestions":['
                        '{"label":"清淡晚餐","prompt":"按清淡口味推荐晚餐","icon":"bowl"},'
                        '{"label":"清淡晚餐","prompt":"按清淡口味推荐晚餐","icon":"leaf"},'
                        '{"label":"高蛋白","prompt":"推荐高蛋白的一餐","icon":"leaf"}],'
                        '"plan_suggestions":['
                        '{"label":"安排三餐","prompt":"安排今天的清淡三餐","icon":"bowl"},'
                        '{"label":"买点什么","prompt":"帮我列采购清单","icon":"bookmark"},'
                        '{"label":"高蛋白计划","prompt":"安排高蛋白饮食","icon":"leaf"}],'
                        '"rotating_copy":["清淡口味的一天，可以从这道菜开始。","今天也要好好吃饭。"],'
                        '"broadcast":"根据你的清淡偏好，今天为你准备了新的首页建议。"}')

        async def noop(*_args, **_kwargs):
            return None

        monkeypatch.setattr(settings, "llm_api_key", "test-key")
        monkeypatch.setattr(settings, "home_suggestions_ai_enabled", True)
        monkeypatch.setattr(hs, "reserve_ai_token_budget", lambda *_a, **_k: {"reservation_id": 1})
        monkeypatch.setattr(hs, "release_ai_reservation_async", noop)
        monkeypatch.setattr(hs, "record_ai_usage_async", noop)
        hs._SUGGESTION_CACHE.clear()
        result = asyncio.run(hs.build_home_suggestions_ai(session, user, client=FakeLLM()))
        assert result["ai_generated"] is True
        assert result["suggestions"][0]["label"] == "清淡晚餐"
        assert result["plan_suggestions"][0]["label"] == "安排三餐"
        assert "清淡" in result["broadcast"]
        assert result["rotating_copy"][0].startswith("清淡")
        assert "**" not in json_text(result)
        assert len(calls) == 1
        asyncio.run(hs.build_home_suggestions_ai(session, user, client=FakeLLM()))
        assert len(calls) == 1
        hs._SUGGESTION_CACHE.clear()


def json_text(value) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)
