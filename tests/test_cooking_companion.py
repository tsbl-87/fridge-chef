"""T-103 烹饪陪伴：每步计时、踩坑提示和文字答疑。"""

import json
from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.services.cooking_companion import build_cooking_guide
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


def _register(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": "烹饪陪伴测试", "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _recipe(client: TestClient, headers: dict[str, str], title: str) -> dict:
    rows = client.get("/api/recipes", headers=headers, params={"query": title}).json()
    return next(row for row in rows if row["title"] == title)


def test_cooking_guide_extracts_step_timers_without_inventing_times(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    fish = _recipe(client, headers, "清蒸鲈鱼")
    guide = client.get(f"/api/recipes/{fish['id']}/cooking-guide", headers=headers)
    assert guide.status_code == 200
    data = guide.json()
    step2 = next(step for step in data["steps"] if step["index"] == 2)
    assert step2["timers"][0]["label"] == "8～10 分钟"
    assert step2["timers"][0]["seconds"] == 480
    assert step2["timers"][0]["max_seconds"] == 600
    assert "先按" in step2["timers"][0]["note"]

    tomato = _recipe(client, headers, "番茄炒蛋")
    plain = client.get(f"/api/recipes/{tomato['id']}/cooking-guide", headers=headers).json()
    assert all(not step["timers"] for step in plain["steps"])
    assert plain["steps"][0]["tips"]
    assert plain["steps"][1]["pitfalls"]
    assert plain["quick_questions"]
    assert any("多久" in q for q in data["quick_questions"])
    assert "拍照" in client.get("/static/recipe.html").text  # 明确说明不会主动要求拍照
    assert client.get(f"/api/recipes/{fish['id']}/cooking-guide").status_code == 401


def test_cooking_question_answers_timer_heat_and_fix_in_plain_text(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    fish = _recipe(client, headers, "清蒸鲈鱼")

    timer = client.post(
        f"/api/recipes/{fish['id']}/cooking-ask",
        headers=headers,
        json={"question": "第2步要多久？", "step_index": 1},
    )
    assert timer.status_code == 200
    assert timer.json()["kind"] == "timer"
    assert timer.json()["step_index"] == 2
    assert "8～10 分钟" in timer.json()["answer"]

    heat = client.post(
        f"/api/recipes/{fish['id']}/cooking-ask",
        headers=headers,
        json={"question": "火候怎么控制？", "step_index": 2},
    )
    assert heat.json()["kind"] == "heat"
    assert "上汽" in heat.json()["answer"]

    salty = client.post(
        f"/api/recipes/{fish['id']}/cooking-ask",
        headers=headers,
        json={"question": "盐放多了怎么办？"},
    )
    assert salty.json()["kind"] == "fix"
    assert "不要" in salty.json()["answer"]
    assert "拍照" not in salty.json()["answer"]

    burnt = client.post(
        f"/api/recipes/{fish['id']}/cooking-ask",
        headers=headers,
        json={"question": "糊了怎么救？"},
    )
    assert "关火" in burnt.json()["answer"]

    assert client.post(
        f"/api/recipes/{fish['id']}/cooking-ask",
        headers=headers,
        json={"question": ""},
    ).status_code == 422
    assert client.post(
        "/api/recipes/999999/cooking-ask",
        headers=headers,
        json={"question": "火候怎么控制？"},
    ).status_code == 404


def test_system_prompt_requires_cooking_answers_and_passive_photo_rule() -> None:
    from app.services.prompt_registry import PROMPT_FILE

    prompt = PROMPT_FILE.read_text(encoding="utf-8")
    assert "烹饪" in prompt
    assert "不主动" in prompt and "拍照" in prompt
    assert "计时" in prompt


def test_builtin_guides_are_curated_per_step_and_do_not_repeat() -> None:
    root = Path(__file__).resolve().parents[1]
    recipes = json.loads(
        (root / "test_support" / "fixtures" / "recipes.json").read_text(encoding="utf-8")
    )
    curated = json.loads(
        (root / "data" / "cooking_guides.json").read_text(encoding="utf-8")
    )["recipes"]
    assert set(curated) == {recipe["title"] for recipe in recipes}

    for recipe in recipes:
        guide = build_cooking_guide(
            SimpleNamespace(
                id=0,
                title=recipe["title"],
                time_minutes=recipe["time_minutes"],
                steps=recipe["steps"],
            )
        )
        entries = curated[recipe["title"]]
        assert len(guide["steps"]) == len(recipe["steps"]) == len(entries)
        assert all(step["tips"] for step in guide["steps"])
        tips = [tip for step in guide["steps"] for tip in step["tips"]]
        pitfalls = [tip for step in guide["steps"] for tip in step["pitfalls"]]
        assert len(tips) == len(set(tips)), recipe["title"]
        assert len(pitfalls) == len(set(pitfalls)), recipe["title"]


def test_tomato_egg_guide_matches_the_step_not_keywords() -> None:
    recipes = json.loads(
        (Path(__file__).resolve().parents[1] / "test_support" / "fixtures" / "recipes.json").read_text(
            encoding="utf-8"
        )
    )
    recipe = next(item for item in recipes if item["title"] == "番茄炒蛋")
    guide = build_cooking_guide(
        SimpleNamespace(
            id=0,
            title=recipe["title"],
            time_minutes=recipe["time_minutes"],
            steps=recipe["steps"],
        )
    )
    step2 = guide["steps"][1]
    step3 = guide["steps"][2]
    assert any("半凝固" in tip for tip in step2["tips"])
    assert not any("收干" in tip or "出水" in tip for tip in step2["tips"])
    assert any("番茄" in tip for tip in step3["tips"])
    assert all("蛋液充分打匀" not in tip for tip in step3["tips"])


def test_custom_recipe_uses_single_non_repeating_fallback_tip_per_step() -> None:
    custom = SimpleNamespace(
        id=999,
        title="番茄炒蛋",
        time_minutes=5,
        is_custom=True,
        steps=[
            "鸡蛋打散加少许盐；番茄切块。",
            "热锅下油，倒入蛋液炒至半熟盛出。",
            "下番茄炒出汁，倒回鸡蛋翻匀，撒葱花出锅。",
        ],
    )
    guide = build_cooking_guide(custom)
    tips = [tip for step in guide["steps"] for tip in step["tips"]]
    pitfalls = [tip for step in guide["steps"] for tip in step["pitfalls"]]
    assert all(len(step["tips"]) <= 1 for step in guide["steps"])
    assert all(len(step["pitfalls"]) <= 1 for step in guide["steps"])
    assert len(tips) == len(set(tips))
    assert len(pitfalls) == len(set(pitfalls))
