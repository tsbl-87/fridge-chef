"""T-104 健身餐单：单日 / 单餐、收藏优先、营养、采购清单与持久保存。"""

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


BASE_PROFILE = {
    "sex": "male",
    "age": 25,
    "height_cm": 175,
    "weight_kg": 70,
    "activity_level": "moderate",
    "goal": "gain_muscle",
    "fitness_goals": ["gain_muscle"],
}


def _register(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": "健身餐单测试", "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _profile(client: TestClient, headers: dict[str, str], **overrides) -> None:
    switched = client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    )
    assert switched.status_code == 200, switched.text
    response = client.put("/api/profile", headers=headers, json={**BASE_PROFILE, **overrides})
    assert response.status_code == 200, response.text


def _recipe_id(client: TestClient, headers: dict[str, str], title: str) -> int:
    rows = client.get("/api/recipes", headers=headers, params={"query": title}).json()
    return next(row["id"] for row in rows if row["title"] == title)


def test_meal_plan_requires_real_profile_for_a_new_user(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    response = client.get("/api/fitness/meal-plan", headers=headers)
    assert response.status_code == 400
    assert "档案" in response.json()["detail"]
    denied = client.get("/api/profile", headers=headers)
    assert denied.status_code == 403
    assert "健身对话" in denied.json()["detail"]
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    assert client.get("/api/profile", headers=headers).json() == {"profile": None, "targets": None}


def test_day_plan_has_all_slots_nutrition_targets_and_shopping_list(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _profile(client, headers)
    response = client.get("/api/fitness/meal-plan", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["scope"] == "day"
    assert data["goal"] == "gain_muscle" and data["goal_label"] == "增肌"
    assert data["targets"]["daily_calories_kcal"] == 2844
    assert data["targets"]["protein_g"] == 126
    assert [meal["slot"] for meal in data["meals"]] == ["breakfast", "lunch", "dinner", "snack"]
    assert len({meal["recipe_id"] for meal in data["meals"]}) == len(data["meals"])
    for meal in data["meals"]:
        assert meal["tier"] in {"favorite", "similar", "general"}
        assert meal["reason"]
        assert meal["calories_per_serving_kcal"] is not None
        assert meal["protein_per_serving_g"] is not None
        assert meal["recipe_servings"] > 0
        assert meal["calories_kcal"] >= 0
    totals = data["totals"]
    assert totals["calories_kcal"] == sum(meal["calories_kcal"] for meal in data["meals"])
    assert totals["protein_g"] == round(sum(meal["protein_g"] for meal in data["meals"]), 1)
    assert data["shopping_list"]["items"]
    assert all("amount" in item and "source_recipes" in item for item in data["shopping_list"]["items"])
    assert any("练前" in item for item in data["advice"])
    assert any("练后" in item for item in data["advice"])
    assert "不构成医疗" in data["disclaimer"]


def test_favorite_qualified_recipe_is_selected_as_favorite_tier(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _profile(client, headers)
    favorite_id = _recipe_id(client, headers, "香煎鸡胸肉")
    favorite = client.post(
        f"/api/recipes/{favorite_id}/favorite", headers=headers, json={"favorite": True}
    )
    assert favorite.status_code == 200
    response = client.get(
        "/api/fitness/meal-plan", headers=headers, params={"scope": "meal", "meal_type": "lunch"}
    )
    assert response.status_code == 200, response.text
    meal = response.json()["meals"][0]
    assert meal["recipe_id"] == favorite_id
    assert meal["is_favorite"] is True
    assert meal["tier"] == "favorite"
    assert "收藏过" in meal["tier_label"]
    assert meal["calories_kcal"] > 0


def test_meal_plan_meal_types_and_shopping_list_persistence(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _profile(client, headers)
    for meal_type in ("pre_workout", "post_workout", "regular"):
        response = client.get(
            "/api/fitness/meal-plan",
            headers=headers,
            params={"scope": "meal", "meal_type": meal_type},
        )
        assert response.status_code == 200, (meal_type, response.text)
        data = response.json()
        assert len(data["meals"]) == 1
        assert data["meals"][0]["slot"] == meal_type
    assert client.get(
        "/api/fitness/meal-plan", headers=headers, params={"scope": "meal"}
    ).status_code == 400

    saved = client.post("/api/fitness/meal-plan/shopping-list", headers=headers)
    assert saved.status_code == 201
    payload = saved.json()
    assert payload["count"] > 0
    assert payload["items"]
    listed = client.get("/api/fitness/shopping-list", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["count"] == payload["count"]
    again = client.post("/api/fitness/meal-plan/shopping-list", headers=headers)
    assert again.json()["count"] == 0


def test_meal_plan_respects_allergens_and_dietary_restrictions(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _profile(client, headers, allergens=["鸡蛋"], dietary_restrictions=["牛肉"])
    response = client.get("/api/fitness/meal-plan", headers=headers)
    assert response.status_code == 200, response.text
    for meal in response.json()["meals"]:
        detail = client.get(f"/api/recipes/{meal['recipe_id']}", headers=headers).json()
        text = detail["title"] + " " + " ".join(item["name"] for item in detail["ingredients"])
        assert "鸡蛋" not in text and "牛肉" not in text and "牛腩" not in text
