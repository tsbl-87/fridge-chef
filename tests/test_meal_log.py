"""T-41 验收：记一餐 → 今日进度（热量 / 蛋白质 / 剩余）→ 撤销。"""

from collections.abc import Generator
from datetime import UTC, date, datetime, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from data.seed import seed_recipes


@pytest.fixture()
def client_ctx():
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
        yield test_client
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _profile(client: TestClient, headers: dict[str, str]) -> None:
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    response = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle",
            "fitness_goals": ["gain_muscle"], "target_weight_kg": 75,
        },
    )
    assert response.status_code == 200


def _tomato_egg(client: TestClient, headers: dict[str, str]) -> dict:
    recipes = client.get("/api/recipes", headers=headers).json()
    return next(recipe for recipe in recipes if recipe["title"] == "番茄炒蛋")


def test_log_meal_updates_daily_progress_and_can_be_deleted(client_ctx) -> None:
    client = client_ctx
    headers = _register(client, "记一餐用户")
    _profile(client, headers)
    recipe = _tomato_egg(client, headers)

    created = client.post(
        "/api/fitness/meals",
        headers=headers,
        json={"recipe_id": recipe["id"], "meal_type": "lunch", "servings": 1},
    )
    assert created.status_code == 201
    meal = created.json()
    assert meal["dish_name"] == "番茄炒蛋"
    assert meal["title"] == "番茄炒蛋"
    assert meal["meal_type"] == "lunch"
    assert meal["servings"] == 1
    assert meal["calories_kcal"] == 260
    assert meal["protein_g"] == 18
    assert meal["source"] == "recipe"

    progress = client.get("/api/fitness/progress", headers=headers)
    assert progress.status_code == 200
    body = progress.json()
    assert body["calories"] == {"consumed": 260.0, "target": 2844, "remaining": 2584.0}
    assert body["protein_g"] == {"consumed": 18.0, "target": 126, "remaining": 108.0}
    assert body["meal_count"] == 1
    assert body["meals"][0]["id"] == meal["id"]

    listed = client.get(
        "/api/fitness/meals", params={"date": date.today().isoformat()}, headers=headers
    )
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [meal["id"]]

    deleted = client.delete(f"/api/fitness/meals/{meal['id']}", headers=headers)
    assert deleted.status_code == 204
    after = client.get("/api/fitness/progress", headers=headers).json()
    assert after["meal_count"] == 0
    assert after["calories"]["consumed"] == 0.0
    assert after["calories"]["remaining"] == 2844
    assert client.delete(f"/api/fitness/meals/{meal['id']}", headers=headers).status_code == 404


def test_manual_meal_and_servings_and_ownership(client_ctx) -> None:
    client = client_ctx
    headers = _register(client, "手工记餐")
    _profile(client, headers)
    manual = client.post(
        "/api/fitness/meals",
        headers=headers,
        json={"dish_name": "自制三明治", "meal_type": "snack", "calories_kcal": 400, "protein_g": 25},
    )
    assert manual.status_code == 201
    assert manual.json()["source"] == "manual"

    recipe = _tomato_egg(client, headers)
    double = client.post(
        "/api/fitness/meals",
        headers=headers,
        json={"recipe_id": recipe["id"], "servings": 2},
    )
    assert double.status_code == 201
    assert double.json()["calories_kcal"] == 520
    assert double.json()["protein_g"] == 36

    assert client.post("/api/fitness/meals", headers=headers, json={}).status_code == 400
    assert client.post("/api/fitness/meals", headers=headers, json={"recipe_id": 99999}).status_code == 404

    other = _register(client, "别人")
    assert client.delete(f"/api/fitness/meals/{manual.json()['id']}", headers=other).status_code == 404
    assert client.get("/api/fitness/meals", headers=other).json() == []

    # Date filtering uses the local calendar day, including timezone conversion.
    local_tz = datetime.now().astimezone().tzinfo
    eaten = datetime.combine(date(2026, 12, 16), time(12), tzinfo=UTC).astimezone(local_tz)
    dated = client.post(
        "/api/fitness/meals",
        headers=headers,
        json={
            "dish_name": "昨天的饭", "meal_type": "dinner", "calories_kcal": 100,
            "eaten_at": eaten.isoformat(),
        },
    )
    assert dated.status_code == 201
    dated_day = dated.json()["eaten_at"]
    target_day = datetime.fromisoformat(dated_day).astimezone(local_tz).date()
    rows = client.get(
        "/api/fitness/meals", params={"date": target_day.isoformat()}, headers=headers
    ).json()
    assert [row["dish_name"] for row in rows] == ["昨天的饭"]
