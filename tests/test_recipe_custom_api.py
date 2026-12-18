"""T-48 验收：制定菜谱草稿、保存、我的菜谱、PATCH / DELETE 权限。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import Recipe
from app.routers import recipes as recipes_router
from app.services.recipe_gen import RecipeDraft, RecipeGenerationError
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


def _register(client: TestClient, username: str = "烹饪用户") -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, body["user"]["id"]


def _draft() -> dict:
    return {
        "title": "番茄牛腩家常菜",
        "description": "候选食材做的一锅炖菜",
        "ingredients": [
            {"name": "牛腩", "amount": "300", "unit": "g"},
            {"name": "番茄", "amount": "2", "unit": "个"},
            {"name": "土豆", "amount": "1", "unit": "个"},
        ],
        "steps": ["牛腩切块焯水。", "番茄炒出汁后加入牛腩。", "加水炖熟后再放土豆。"],
        "time_minutes": 50,
        "difficulty": "medium",
        "servings": 2,
        "calories_kcal": 430,
        "protein_g": 32.5,
        "carbs_g": 28,
        "fat_g": 20,
        "goal_tags": ["gain_muscle"],
    }


def test_generate_is_draft_only_and_passes_user_context(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client)
    captured = {}

    async def fake_generate(**kwargs):
        captured.update(kwargs)
        return RecipeDraft.model_validate(_draft())

    monkeypatch.setattr(recipes_router, "generate_recipe_draft", fake_generate)
    response = client.post(
        "/api/recipes/generate",
        headers=headers,
        json={
            "ingredients": ["鸡蛋"],
            "extra_ingredients": ["牛腩", "番茄", "土豆"],
            "goal": "gain_muscle",
            "cuisine": "家常",
            "servings": 2,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "番茄牛腩家常菜"
    assert body["source"] == "ai"
    assert "id" not in body and "owner_id" not in body
    assert captured == {
        "ingredients": ["鸡蛋"],
        "extra_ingredients": ["牛腩", "番茄", "土豆"],
        "goal": "gain_muscle",
        "cuisine": "家常",
        "servings": 2,
    }
    with Session(engine) as session:
        assert session.exec(select(Recipe).where(Recipe.owner_id == user_id)).all() == []

    assert client.post(
        "/api/recipes/generate", headers=headers, json={"ingredients": []}
    ).status_code == 400
    bad = client.post(
        "/api/recipes/generate", headers=headers, json={"ingredients": ["盐"], "extra_ingredients": ["水"]}
    )
    assert bad.status_code == 400
    assert "没想出菜谱，请换个食材组合" in bad.json()["detail"]

    async def fail_generate(**kwargs):
        raise RecipeGenerationError("生成失败，请重试")

    monkeypatch.setattr(recipes_router, "generate_recipe_draft", fail_generate)
    failed = client.post(
        "/api/recipes/generate", headers=headers, json={"ingredients": ["鸡蛋"]}
    )
    assert failed.status_code == 502
    assert failed.json()["detail"] == "生成失败，请重试"


def test_custom_save_mine_visibility_and_patch_delete(ctx) -> None:
    client, engine = ctx
    headers, user_id = _register(client, "我的菜谱用户")
    other_headers, _ = _register(client, "别人菜谱用户")
    created = client.post("/api/recipes/custom", headers=headers, json=_draft())
    assert created.status_code == 201
    saved = created.json()
    rid = saved["id"]
    assert saved["owner_id"] == user_id
    assert saved["is_custom"] is True
    assert saved["source"] == "ai"
    assert saved["title"] == "番茄牛腩家常菜"
    with Session(engine) as session:
        row = session.get(Recipe, rid)
        assert row is not None and row.owner_id == user_id and row.is_custom is True

    mine = client.get("/api/recipes/mine", headers=headers)
    assert mine.status_code == 200
    assert [row["id"] for row in mine.json()] == [rid]
    assert rid in [row["id"] for row in client.get("/api/recipes", headers=headers).json()]
    assert client.get("/api/recipes/mine", headers=other_headers).json() == []
    assert client.get(f"/api/recipes/{rid}", headers=other_headers).status_code == 404
    assert client.patch(f"/api/recipes/{rid}", headers=other_headers, json={"title": "偷改"}).status_code == 404
    assert client.delete(f"/api/recipes/{rid}", headers=other_headers).status_code == 404

    patched = client.patch(
        f"/api/recipes/{rid}", headers=headers, json={"title": "我的改名菜", "servings": 3}
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "我的改名菜"
    assert patched.json()["servings"] == 3
    assert patched.json()["steps"] == _draft()["steps"]
    assert client.patch(
        f"/api/recipes/{rid}", headers=headers, json={"steps": ["一步", "两步"]}
    ).status_code == 422
    assert client.patch(
        f"/api/recipes/{rid}", headers=headers, json={"time_minutes": 4}
    ).status_code == 422

    # 内置菜谱不能通过自定义菜谱 PATCH / DELETE 修改或删除。
    builtin_id = next(row["id"] for row in client.get("/api/recipes", headers=headers).json() if row["is_custom"] is False)
    assert client.patch(f"/api/recipes/{builtin_id}", headers=headers, json={"title": "x"}).status_code == 404
    assert client.delete(f"/api/recipes/{builtin_id}", headers=headers).status_code == 404
    assert client.get(f"/api/recipes/{builtin_id}", headers=headers).status_code == 200

    deleted = client.delete(f"/api/recipes/{rid}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/recipes/{rid}", headers=headers).status_code == 404
    assert client.get("/api/recipes/mine", headers=headers).json() == []
