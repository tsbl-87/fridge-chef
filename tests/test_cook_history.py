"""T-163 做菜历史：记一笔、取最近记录、按用户隔离、菜谱不可见 404。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import Recipe


@pytest.fixture()
def api() -> Generator:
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
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def test_cook_history_log_list_and_isolation(api) -> None:
    client, engine = api
    headers_a, user_a = _register(client, "做过甲")
    headers_b, _ = _register(client, "做过乙")
    with Session(engine) as session:
        recipe = Recipe(title="番茄炒蛋", owner_id=user_a, is_custom=True)
        session.add(recipe)
        session.commit()
        session.refresh(recipe)
        recipe_id = recipe.id

    assert client.post("/api/cook-history", json={"recipe_id": recipe_id}).status_code == 401
    assert client.get("/api/cook-history", headers=headers_a).json() == {"count": 0, "items": []}

    first = client.post("/api/cook-history", headers=headers_a, json={"recipe_id": recipe_id})
    assert first.status_code == 201
    assert first.json()["recipe_id"] == recipe_id and first.json()["recipe_title"] == "番茄炒蛋"
    assert first.json()["cooked_at"]
    second = client.post("/api/cook-history", headers=headers_a, json={"recipe_id": recipe_id})
    assert second.status_code == 201

    listed = client.get("/api/cook-history", headers=headers_a).json()
    assert listed["count"] == 2
    assert listed["items"][0]["id"] == second.json()["id"]
    assert all(item["recipe_title"] == "番茄炒蛋" for item in listed["items"])
    assert client.get("/api/cook-history?limit=1", headers=headers_a).json()["count"] == 1

    assert client.get("/api/cook-history", headers=headers_b).json()["count"] == 0
    assert client.post("/api/cook-history", headers=headers_b, json={"recipe_id": recipe_id}).status_code == 404
    assert client.post("/api/cook-history", headers=headers_a, json={"recipe_id": 999999}).status_code == 404
    assert client.get("/api/cook-history?limit=0", headers=headers_a).status_code == 422
