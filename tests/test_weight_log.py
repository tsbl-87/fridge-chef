"""T-42 验收：记体重 → 历史 + 趋势 + 距目标。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app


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
        yield test_client
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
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
            "activity_level": "moderate", "goal": "maintain", "target_weight_kg": 65,
        },
    )
    assert response.status_code == 200


def test_weight_history_trend_and_target(client_ctx) -> None:
    client = client_ctx
    headers = _register(client, "记体重用户")
    _profile(client, headers)

    empty = client.get("/api/fitness/weight", headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {
        "records": [],
        "trend": [],
        "latest_weight_kg": None,
        "previous_weight_kg": None,
        "change_kg": None,
        "trend_direction": None,
        "target_weight_kg": 65.0,
        "distance_to_target_kg": None,
    }

    first = client.post("/api/fitness/weight", headers=headers, json={"weight_kg": 70})
    assert first.status_code == 201
    assert first.json()["weight_kg"] == 70

    second = client.post("/api/fitness/weight", headers=headers, json={"weight_kg": 68.5})
    assert second.status_code == 201

    history = client.get("/api/fitness/weight", headers=headers).json()
    assert [record["weight_kg"] for record in history["records"]] == [70, 68.5]
    assert [point["weight_kg"] for point in history["trend"]] == [70, 68.5]
    assert history["latest_weight_kg"] == 68.5
    assert history["previous_weight_kg"] == 70
    assert history["change_kg"] == -1.5
    assert history["trend_direction"] == "down"
    assert history["target_weight_kg"] == 65
    assert history["distance_to_target_kg"] == 3.5


def test_weight_isolation_validation_and_limit(client_ctx) -> None:
    client = client_ctx
    headers = _register(client, "体重隔离")
    _profile(client, headers)
    for value in (70, 68.5, 67.5):
        assert client.post(
            "/api/fitness/weight", headers=headers, json={"weight_kg": value}
        ).status_code == 201

    limited = client.get("/api/fitness/weight", params={"limit": 2}, headers=headers).json()
    assert [record["weight_kg"] for record in limited["records"]] == [68.5, 67.5]
    assert limited["change_kg"] == -1

    assert client.get("/api/fitness/weight").status_code == 401
    assert client.post("/api/fitness/weight", headers=headers, json={"weight_kg": 0}).status_code == 422
    assert client.post("/api/fitness/weight", headers=headers, json={"weight_kg": 301}).status_code == 422

    other = _register(client, "另一个体重用户")
    other_history = client.get("/api/fitness/weight", headers=other).json()
    assert other_history["records"] == []
    assert other_history["latest_weight_kg"] is None
