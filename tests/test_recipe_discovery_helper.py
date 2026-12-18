"""T-101/T-102：菜谱多维查询、份量换算与缺料替代建议。"""

from collections.abc import Generator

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


def _register(client: TestClient, username: str = "菜单探索者") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _find(client: TestClient, headers: dict[str, str], title: str) -> dict:
    rows = client.get("/api/recipes", headers=headers, params={"query": title}).json()
    return next(row for row in rows if row["title"] == title)


def test_recipe_filters_cover_cuisine_scene_difficulty_and_full_text(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    options = client.get("/api/recipes/filters", headers=headers)
    assert options.status_code == 200
    payload = options.json()
    assert {"家常菜", "川菜", "粤菜", "西式", "西北菜"} <= set(payload["cuisines"])
    assert {"早餐", "一人食", "聚餐", "轻食", "下饭", "时令"} <= set(payload["meal_scenes"])
    assert {"easy", "medium"} == {row["value"] for row in payload["difficulties"]}

    spicy = client.get("/api/recipes", headers=headers, params={"cuisine": "川菜"})
    assert spicy.status_code == 200
    assert len(spicy.json()) >= 4
    assert all(row["cuisine"] == "川菜" for row in spicy.json())
    assert "麻婆豆腐" in {row["title"] for row in spicy.json()}

    breakfast = client.get("/api/recipes", headers=headers, params={"scene": "早餐"})
    assert len(breakfast.json()) >= 4
    assert all(
        "早餐" in row["meal_scenes"] or "早餐" in row["tags"]
        for row in breakfast.json()
    )

    medium = client.get("/api/recipes", headers=headers, params={"difficulty": "中等"})
    assert len(medium.json()) >= 10
    assert all(row["difficulty"] == "medium" for row in medium.json())
    assert client.get("/api/recipes", headers=headers, params={"difficulty": "easy"}).json()

    # 菜系和用餐场景也进入全文字段，不用只靠标题猜。
    searched = client.get("/api/recipes", headers=headers, params={"query": "川菜"})
    assert "麻婆豆腐" in {row["title"] for row in searched.json()}
    combined = client.get(
        "/api/recipes", headers=headers, params={"scene": "一人食", "difficulty": "easy"}
    )
    assert combined.status_code == 200
    assert combined.json()


def test_recipe_scale_servings_scales_ingredients_and_nutrition(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    tomato_egg = _find(client, headers, "番茄炒蛋")
    scaled = client.get(
        f"/api/recipes/{tomato_egg['id']}/scale", headers=headers, params={"servings": 4}
    )
    assert scaled.status_code == 200
    data = scaled.json()
    assert data["base_servings"] == 2
    assert data["target_servings"] == 4
    assert data["factor"] == 2.0
    ingredients = {row["name"]: row for row in data["ingredients"]}
    assert ingredients["番茄"]["scaled_amount"] == "4 个"
    assert ingredients["鸡蛋"]["scaled_amount"] == "6 个"
    assert data["per_serving"]["calories_kcal"] == 260
    assert data["total_for_target"]["calories_kcal"] == 1040

    mapo = _find(client, headers, "麻婆豆腐")
    pepper = client.get(
        f"/api/recipes/{mapo['id']}/scale", headers=headers, params={"servings": 3}
    ).json()
    pepper_row = next(row for row in pepper["ingredients"] if row["name"] == "花椒粉")
    assert pepper_row["scalable"] is False
    assert pepper_row["scaled_amount"] == "少许"
    assert "按口味" in pepper_row["note"]
    assert client.get(
        f"/api/recipes/{tomato_egg['id']}/scale", headers=headers, params={"servings": 0}
    ).status_code == 422


def test_substitution_advice_uses_given_ingredients_or_pantry(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    tomato_egg = _find(client, headers, "番茄炒蛋")

    partial = client.get(
        f"/api/recipes/{tomato_egg['id']}/substitutions",
        headers=headers,
        params=[("have", "鸡蛋"), ("have", "番茄")],
    )
    assert partial.status_code == 200
    data = partial.json()
    assert [row["name"] for row in data["missing"]] == ["葱"]
    assert data["missing"][0]["options"]
    assert data["all_available"] is False

    complete = client.get(
        f"/api/recipes/{tomato_egg['id']}/substitutions",
        headers=headers,
        params={"have": "鸡蛋,番茄,葱"},
    )
    assert complete.json()["all_available"] is True
    assert complete.json()["missing"] == []

    assert client.post(
        "/api/pantry/items", headers=headers, json={"name": "鸡蛋", "quantity": 1, "unit": "个"}
    ).status_code == 201
    from_pantry = client.get(
        f"/api/recipes/{tomato_egg['id']}/substitutions", headers=headers
    )
    assert from_pantry.status_code == 200
    assert {"番茄", "葱"} <= {row["name"] for row in from_pantry.json()["missing"]}

    assert client.get(f"/api/recipes/{tomato_egg['id']}/substitutions").status_code == 401
    assert client.get(
        "/api/recipes/999999/scale", headers=headers, params={"servings": 2}
    ).status_code == 404
