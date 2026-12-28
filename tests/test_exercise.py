"""T-83 验收：运动库、按目标推荐、水平 / 时间过滤、接口。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import User
from app.services.exercise_engine import (
    GOAL_LABELS,
    load_exercises,
    recommend_exercises,
)
from app.services.tools import execute_tool


def test_exercises_json_valid() -> None:
    rows = load_exercises()
    assert len(rows) >= 30
    assert len({r["name"] for r in rows}) == len(rows)
    required = {
        "name", "category", "muscle_groups", "equipment", "difficulty",
        "minutes", "sets", "reps", "rest_seconds", "calories_per_minute",
        "goal_tags", "steps",
    }
    for row in rows:
        assert required <= set(row)
        assert row["category"] in {"力量", "有氧", "核心", "拉伸"}
        assert row["difficulty"] in {"入门", "进阶"}
        assert row["goal_tags"] and set(row["goal_tags"]) <= set(GOAL_LABELS)
        assert row["minutes"] > 0 and row["sets"] > 0 and row["steps"]


def test_goals_produce_different_recommendations() -> None:
    rows = load_exercises()
    muscle = recommend_exercises(rows, "gain_muscle", limit=5)
    fat = recommend_exercises(rows, "lose_fat", limit=5)
    assert muscle["goal_label"] == "增肌"
    assert fat["goal_label"] == "减脂"
    assert all("gain_muscle" in e["goal_tags"] for e in muscle["exercises"])
    assert all("lose_fat" in e["goal_tags"] for e in fat["exercises"])
    assert any(e["category"] == "力量" for e in muscle["exercises"])
    assert {e["name"] for e in muscle["exercises"]} != {e["name"] for e in fat["exercises"]}
    fits = [e["goal_fit"] for e in muscle["exercises"]]
    assert fits == sorted(fits, reverse=True)
    assert muscle["total_minutes"] == sum(e["minutes"] for e in muscle["exercises"])
    assert "仅供参考" in muscle["disclaimer"]


def test_level_and_time_filters() -> None:
    rows = load_exercises()
    beginner = recommend_exercises(rows, "gain_muscle", level="beginner", limit=20)
    assert beginner["exercises"]
    assert all(e["difficulty"] == "入门" for e in beginner["exercises"])
    short = recommend_exercises(rows, "lose_fat", max_time_minutes=30, limit=20)
    assert short["exercises"]
    assert short["total_minutes"] <= 30
    assert short["count"] == len(short["exercises"])


def test_invalid_goal_and_goal_from_profile_in_tool() -> None:
    with pytest.raises(ValueError):
        recommend_exercises(load_exercises(), "not-a-goal")
    user = User(username="锻炼", password_hash="x", goal="gain_muscle")
    result = execute_tool(
        "get_fitness_advice", {"mode": "exercises", "limit": 3}, current_user=user, session=None
    )
    assert result["goal"] == "gain_muscle"
    assert len(result["exercises"]) == 3
    no_goal = execute_tool(
        "get_fitness_advice", {"mode": "exercises"},
        current_user=User(username="x", password_hash="x"), session=None,
    )
    assert "error" in no_goal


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


def test_exercise_api(client_ctx) -> None:
    client, engine = client_ctx
    assert client.get("/api/fitness/exercises", params={"goal": "gain_muscle"}).status_code == 401
    response = client.post("/api/auth/register", json={"username": "练起来", "password": "secret123"})
    body = response.json()
    headers = {"Authorization": "Bearer " + body["access_token"]}

    result = client.get(
        "/api/fitness/exercises", params={"goal": "gain_muscle", "limit": 3}, headers=headers
    )
    assert result.status_code == 200
    assert result.json()["goal"] == "gain_muscle"
    assert len(result.json()["exercises"]) == 3
    assert result.json()["exercises"][0]["name"]

    assert client.get("/api/fitness/exercises", headers=headers).status_code == 400
    with Session(engine) as session:
        user = session.get(User, body["user"]["id"])
        assert user is not None
        user.goal = "lose_fat"
        session.add(user)
        session.commit()
    from_profile = client.get("/api/fitness/exercises", headers=headers)
    assert from_profile.status_code == 200
    assert from_profile.json()["goal"] == "lose_fat"
    assert client.get(
        "/api/fitness/exercises", params={"goal": "not-a-goal"}, headers=headers
    ).status_code == 422
    short = client.get(
        "/api/fitness/exercises", params={"goal": "lose_fat", "max_time_minutes": 20}, headers=headers
    )
    assert short.status_code == 200
    assert short.json()["total_minutes"] <= 20


def test_daily_advice_api(client_ctx) -> None:
    client, _ = client_ctx
    assert client.get("/api/fitness/daily-advice", params={"goal": "gain_muscle"}).status_code == 401
    reg = client.post("/api/auth/register", json={"username": "每日建议用户", "password": "secret123"})
    headers = {"Authorization": "Bearer " + reg.json()["access_token"]}
    assert client.get("/api/fitness/daily-advice", headers=headers).status_code == 400
    ok = client.get(
        "/api/fitness/daily-advice",
        params={"goal": "gain_muscle", "date": "2026-12-17"},
        headers=headers,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["date"] == "2026-12-17"
    assert body["goal"] == "gain_muscle"
    assert body["advice"]["nutrition"]
    assert body["workout"]
    assert client.get(
        "/api/fitness/daily-advice",
        params={"goal": "gain_muscle", "date": "bad-date"},
        headers=headers,
    ).status_code == 422
