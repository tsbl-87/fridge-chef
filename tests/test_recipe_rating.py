"""T-145 菜谱好吃评分：POST /api/recipes/{id}/rate upsert + rating_avg/count 更新。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import Recipe
from data.seed import seed_recipes


@pytest.fixture()
def api() -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed_session:
        seed_recipes(seed_session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_rating_upsert_and_average(api) -> None:
    client, engine = api
    with Session(engine) as session:
        recipe = session.exec(select(Recipe)).first()
        assert recipe is not None
        recipe_id = recipe.id
    headers_a = _register(client, "评分甲")
    headers_b = _register(client, "评分乙")

    first = client.post(f"/api/recipes/{recipe_id}/rate", headers=headers_a, json={"rating": 5})
    assert first.status_code == 200, first.text
    assert first.json() == {
        "recipe_id": recipe_id,
        "my_rating": 5,
        "rating_avg": 5.0,
        "rating_count": 1,
    }

    # 同一用户重复打分 → upsert，不新增行。
    upsert = client.post(f"/api/recipes/{recipe_id}/rate", headers=headers_a, json={"rating": 3})
    assert upsert.status_code == 200
    assert upsert.json()["rating_avg"] == 3.0 and upsert.json()["rating_count"] == 1

    other = client.post(f"/api/recipes/{recipe_id}/rate", headers=headers_b, json={"rating": 5})
    assert other.status_code == 200
    assert other.json()["rating_avg"] == 4.0 and other.json()["rating_count"] == 2

    detail = client.get(f"/api/recipes/{recipe_id}", headers=headers_a)
    assert detail.status_code == 200
    assert detail.json()["rating_avg"] == 4.0
    assert detail.json()["rating_count"] == 2


def test_rating_validation_auth_and_404(api) -> None:
    client, engine = api
    with Session(engine) as session:
        rid = session.exec(select(Recipe)).first().id
    headers = _register(client, "评分校验用户")
    assert client.post(f"/api/recipes/{rid}/rate", json={"rating": 5}).status_code == 401
    assert (
        client.post(f"/api/recipes/{rid}/rate", headers=headers, json={"rating": 0}).status_code
        == 422
    )
    assert (
        client.post(f"/api/recipes/{rid}/rate", headers=headers, json={"rating": 6}).status_code
        == 422
    )
    assert (
        client.post("/api/recipes/999999/rate", headers=headers, json={"rating": 5}).status_code
        == 404
    )
