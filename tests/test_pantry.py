"""T-11 验收：食材 CRUD、排序筛选、401、跨用户 404（AC-02 / AC-10a/b）。"""

from collections.abc import Generator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app


@pytest.fixture()
def client():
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


def _register(client: TestClient, username: str = "龙") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_crud_flow(client: TestClient) -> None:
    headers = _register(client)

    assert client.get("/api/pantry/items", headers=headers).json() == []

    created = client.post(
        "/api/pantry/items",
        headers=headers,
        json={"name": "鸡蛋", "quantity": 6, "unit": "个", "expires_at": "2030-01-01"},
    )
    assert created.status_code == 201
    item = created.json()
    item_id = item["id"]
    assert item["name"] == "鸡蛋"
    assert item["quantity"] == 6

    listed = client.get("/api/pantry/items", headers=headers)
    assert listed.status_code == 200
    assert [i["name"] for i in listed.json()] == ["鸡蛋"]

    patched = client.patch(f"/api/pantry/items/{item_id}", headers=headers, json={"quantity": 3})
    assert patched.status_code == 200
    assert patched.json()["quantity"] == 3
    assert client.get("/api/pantry/items", headers=headers).json()[0]["quantity"] == 3

    deleted = client.delete(f"/api/pantry/items/{item_id}", headers=headers)
    assert deleted.status_code == 204
    assert client.get("/api/pantry/items", headers=headers).json() == []
    assert client.delete(f"/api/pantry/items/{item_id}", headers=headers).status_code == 404


def test_bulk_and_clear_expiry(client: TestClient) -> None:
    headers = _register(client)
    response = client.post(
        "/api/pantry/items/bulk",
        headers=headers,
        json={"items": [{"name": "番茄"}, {"name": "青椒", "quantity": 2, "unit": "个"}]},
    )
    assert response.status_code == 200
    assert response.json()[0]["name"] == "番茄"
    assert len(client.get("/api/pantry/items", headers=headers).json()) == 2

    item_id = response.json()[0]["id"]
    assert client.patch(
        f"/api/pantry/items/{item_id}",
        headers=headers,
        json={"name": "西红柿", "expires_at": "2030-01-02"},
    ).json()["expires_at"] == "2030-01-02"
    assert client.patch(
        f"/api/pantry/items/{item_id}", headers=headers, json={"expires_at": None}
    ).json()["expires_at"] is None


def test_unauthorized_returns_401(client: TestClient) -> None:
    assert client.get("/api/pantry/items").status_code == 401
    assert client.post("/api/pantry/items", json={"name": "鸡蛋"}).status_code == 401
    assert client.patch("/api/pantry/items/1", json={"quantity": 2}).status_code == 401
    assert client.delete("/api/pantry/items/1").status_code == 401


def test_other_user_gets_404(client: TestClient) -> None:
    headers_a = _register(client, "用户A")
    headers_b = _register(client, "用户B")
    item_id = client.post(
        "/api/pantry/items", headers=headers_a, json={"name": "鸡蛋"}
    ).json()["id"]

    assert client.get("/api/pantry/items", headers=headers_b).json() == []
    assert client.delete(f"/api/pantry/items/{item_id}", headers=headers_b).status_code == 404
    assert client.patch(
        f"/api/pantry/items/{item_id}", headers=headers_b, json={"quantity": 99}
    ).status_code == 404
    assert client.get("/api/pantry/items", headers=headers_a).json()[0]["quantity"] == 1


def test_expiring_filter_and_expired_first(client: TestClient) -> None:
    headers = _register(client)
    today = date.today()
    for name, expiry in [
        ("过期", today - timedelta(days=2)),
        ("即将", today + timedelta(days=1)),
        ("遥远", today + timedelta(days=5)),
    ]:
        assert client.post(
            "/api/pantry/items",
            headers=headers,
            json={"name": name, "expires_at": expiry.isoformat()},
        ).status_code == 201
    assert client.post(
        "/api/pantry/items", headers=headers, json={"name": "无日期"}
    ).status_code == 201

    all_items = client.get("/api/pantry/items", headers=headers).json()
    assert [i["name"] for i in all_items] == ["过期", "即将", "遥远", "无日期"]

    expiring = client.get("/api/pantry/items?expiring_in_days=2", headers=headers).json()
    assert [i["name"] for i in expiring] == ["过期", "即将"]


def test_validation(client: TestClient) -> None:
    headers = _register(client)
    assert client.post("/api/pantry/items", headers=headers, json={"name": "   "}).status_code == 422
    assert client.post(
        "/api/pantry/items", headers=headers, json={"name": "鸡蛋", "quantity": 0}
    ).status_code == 422
    assert client.post(
        "/api/pantry/items", headers=headers, json={"name": "鸡蛋", "expires_at": "不是日期"}
    ).status_code == 422
