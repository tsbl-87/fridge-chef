"""T-162 购物清单：CRUD、用户隔离、按菜谱一键加缺料（跳过已有/在冰箱的）。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import PantryItem, Recipe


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


def test_shopping_crud_and_user_isolation(api) -> None:
    client, _engine = api
    headers_a, _ = _register(client, "购物甲")
    headers_b, _ = _register(client, "购物乙")
    assert client.get("/api/shopping/items", headers=headers_a).json() == {"count": 0, "items": []}

    created = client.post(
        "/api/shopping/items",
        headers=headers_a,
        json={"name": " 牛奶 ", "quantity": " 2 ", "unit": "盒"},
    )
    assert created.status_code == 201
    item = created.json()
    assert item["name"] == "牛奶" and item["quantity"] == "2" and item["unit"] == "盒"
    assert item["done"] is False
    item_id = item["id"]

    listed = client.get("/api/shopping/items", headers=headers_a).json()
    assert listed["count"] == 1 and listed["items"][0]["name"] == "牛奶"

    checked = client.patch(
        f"/api/shopping/items/{item_id}", headers=headers_a, json={"done": True}
    )
    assert checked.status_code == 200 and checked.json()["done"] is True
    edited = client.patch(
        f"/api/shopping/items/{item_id}",
        headers=headers_a,
        json={"name": "鲜牛奶", "quantity": "1", "unit": "瓶"},
    )
    assert edited.status_code == 200
    assert edited.json()["name"] == "鲜牛奶" and edited.json()["quantity"] == "1"

    assert client.get("/api/shopping/items", headers=headers_b).json()["count"] == 0
    assert client.patch(f"/api/shopping/items/{item_id}", headers=headers_b, json={"done": False}).status_code == 404
    assert client.delete(f"/api/shopping/items/{item_id}", headers=headers_b).status_code == 404

    deleted = client.delete(f"/api/shopping/items/{item_id}", headers=headers_a)
    assert deleted.status_code == 204
    assert client.get("/api/shopping/items", headers=headers_a).json()["count"] == 0
    assert client.post("/api/shopping/items", headers=headers_a, json={"name": "   "}).status_code == 422


def test_shopping_from_recipe_adds_only_missing_once(api) -> None:
    client, engine = api
    headers_a, user_a = _register(client, "缺料甲")
    headers_b, _ = _register(client, "缺料乙")
    with Session(engine) as session:
        session.add(PantryItem(user_id=user_a, name="番茄"))
        recipe = Recipe(
            title="番茄鸡蛋",
            ingredients=[{"name": "番茄"}, {"name": "鸡蛋"}, {"name": "葱"}],
            owner_id=user_a,
            is_custom=True,
        )
        session.add(recipe)
        session.commit()
        session.refresh(recipe)
        recipe_id = recipe.id

    first = client.post(f"/api/shopping/from-recipe/{recipe_id}", headers=headers_a)
    assert first.status_code == 201
    body = first.json()
    assert body["count"] == 2
    assert {item["name"] for item in body["items"]} == {"鸡蛋", "葱"}

    second = client.post(f"/api/shopping/from-recipe/{recipe_id}", headers=headers_a)
    assert second.status_code == 201 and second.json()["count"] == 0

    listed = client.get("/api/shopping/items", headers=headers_a).json()
    assert listed["count"] == 2
    assert client.post(f"/api/shopping/from-recipe/{recipe_id}", headers=headers_b).status_code == 404
    assert client.post("/api/shopping/from-recipe/999999", headers=headers_a).status_code == 404
