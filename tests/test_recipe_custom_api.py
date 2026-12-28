"""T-48 验收：制定菜谱草稿、保存、我的菜谱、PATCH / DELETE 权限。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session, init_db
from app.main import app
from app.models import Recipe, User
from app.routers import recipes as recipes_router
from app.services.fitness import apply_profile_direction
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
    monkeypatch.setattr(recipes_router, "search_recipe_references", lambda **_kwargs: [])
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
    assert captured["ingredients"] == ["鸡蛋"]
    assert captured["extra_ingredients"] == ["牛腩", "番茄", "土豆"]
    assert captured["goal"] == "gain_muscle"
    assert captured["cuisine"] == "家常"
    assert captured["servings"] == 2
    assert captured["context"].direction == "fitness"
    assert "身体档案还不完整" in captured["context"].prompt
    assert captured["research_references"] == []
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


def test_generate_goal_none_ignores_fitness_goal_but_keeps_safety(ctx, monkeypatch) -> None:
    """制定菜谱选「无」：不沿用档案的减脂目标/宏量约束，但过敏、忌口、慢病限制仍在。"""
    client, _engine = ctx
    headers, _user_id = _register(client, "无目标验收")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    saved = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "lose_fat",
            "fitness_goals": ["lose_fat"], "allergens": ["花生"],
            "dietary_restrictions": ["不吃香菜"], "chronic_tags": ["hypertension"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert client.get("/api/profile/direction", headers=headers).json()["direction"] == "fitness"
    captured = {}

    async def fake_generate(**kwargs):
        captured.update(kwargs)
        return RecipeDraft.model_validate(_draft())

    monkeypatch.setattr(recipes_router, "generate_recipe_draft", fake_generate)
    monkeypatch.setattr(recipes_router, "search_recipe_references", lambda **_kwargs: [])

    # 对照：不传 goal 时沿用档案的 fitness / 减脂目标上下文。
    followed = client.post(
        "/api/recipes/generate", headers=headers,
        json={"ingredients": ["鸡蛋"], "extra_ingredients": ["番茄", "土豆"]},
    )
    assert followed.status_code == 200, followed.text
    assert captured["goal"] == "lose_fat"
    assert captured["context"].direction == "fitness"
    assert captured["context"].daily_calorie_target is not None

    # 选「无」：本次 goal=None，走普通均衡提示，不给健身目标宏量数字。
    captured.clear()
    plain = client.post(
        "/api/recipes/generate", headers=headers,
        json={"ingredients": ["鸡蛋"], "extra_ingredients": ["番茄", "土豆"], "goal": "none"},
    )
    assert plain.status_code == 200, plain.text
    assert captured["goal"] is None
    context = captured["context"]
    assert context.direction == "healthy"
    assert context.daily_calorie_target is None and context.protein_target_g is None
    assert context.summary.startswith("普通饮食")
    assert "减脂" not in context.prompt and "每日蛋白质目标" not in context.prompt
    # 安全边界必须保留。
    assert {"花生", "不吃香菜"}.issubset(set(context.avoid_terms))
    assert "高血压" in context.prompt and "每日钠不超过约 2000 mg" in context.prompt
    # 显式选了具体目标时仍按覆盖值生效（向后兼容）。
    captured.clear()
    override = client.post(
        "/api/recipes/generate", headers=headers,
        json={"ingredients": ["鸡蛋"], "goal": "gain_muscle"},
    )
    assert override.status_code == 200, override.text
    assert captured["goal"] == "gain_muscle"
    assert captured["context"].direction == "fitness"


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


def test_generate_passes_medical_limits_and_attaches_web_references(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client, "医疗忌口验收")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    saved = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
            "allergens": ["花生"], "dietary_restrictions": ["不吃牛肉"],
            "medical_notes": "糖尿病：避免含糖饮料",
        },
    )
    assert saved.status_code == 200
    with Session(engine) as session:
        user = session.get(User, user_id)
        assert user is not None
        apply_profile_direction(user, "medical")
        session.add(user)
        session.commit()

    references = [{
        "title": "番茄鸡蛋食谱",
        "url": "https://example.test/recipe",
        "snippet": "番茄鸡蛋的家常做法",
    }]
    captured = {}

    async def fake_generate(**kwargs):
        captured.update(kwargs)
        return RecipeDraft.model_validate({
            **_draft(),
            "personalization_note": kwargs["context"].summary,
            "nutrition_notes": "蛋白质来自鸡蛋，搭配番茄。",
            "references": kwargs["research_references"],
        })

    monkeypatch.setattr(recipes_router, "search_recipe_references", lambda **_kwargs: references)
    monkeypatch.setattr(recipes_router, "generate_recipe_draft", fake_generate)
    response = client.post(
        "/api/recipes/generate", headers=headers, json={"ingredients": ["鸡蛋", "番茄"]}
    )
    assert response.status_code == 200
    context = captured["context"]
    assert context.direction == "medical"
    assert {"花生", "不吃牛肉"}.issubset(set(context.avoid_terms))
    assert "糖尿病：避免含糖饮料" in context.prompt
    assert captured["research_references"] == references
    body = response.json()
    assert body["personalization_note"].startswith("医疗健康模式")
    assert body["nutrition_notes"] == "蛋白质来自鸡蛋，搭配番茄。"
    assert body["references"][0]["url"] == "https://example.test/recipe"
    assert "已参考网络检索的 1 条结果" in body["research_note"]


def test_favorite_toggle_note_group_list_patch_and_owner(ctx) -> None:
    client, _engine = ctx
    headers, _user_id = _register(client, "收藏夹用户")
    other_headers, _ = _register(client, "收藏别人")
    assert client.get("/api/recipes/favorites", headers=headers).json() == []

    added = client.post(
        "/api/recipes/1/favorite",
        headers=headers,
        json={"favorite": True, "note": "周末做", "group_name": "周末硬菜"},
    )
    assert added.status_code == 200
    body = added.json()
    assert body["favorited"] is True
    favorite = body["favorite"]
    assert favorite["note"] == "周末做"
    assert favorite["group_name"] == "周末硬菜"
    favorite_id = favorite["id"]

    # 重复给 favorite=true 不产生第二条。
    duplicated = client.post(
        "/api/recipes/1/favorite",
        headers=headers,
        json={"favorite": True, "note": "还是这条"},
    )
    assert duplicated.json()["favorite"]["id"] == favorite_id
    assert duplicated.json()["favorite"]["note"] == "还是这条"
    favorites = client.get("/api/recipes/favorites", headers=headers).json()
    assert len(favorites) == 1
    assert favorites[0]["recipe"]["title"]
    assert favorites[0]["group_name"] == "周末硬菜"
    assert client.get("/api/recipes/favorites?group=周末硬菜", headers=headers).json()[0]["id"] == favorite_id
    assert client.get("/api/recipes/favorites?group=快手菜", headers=headers).json() == []

    patched = client.patch(
        f"/api/recipes/favorites/{favorite_id}",
        headers=headers,
        json={"note": "改备注", "group_name": "快手菜"},
    )
    assert patched.status_code == 200
    assert patched.json()["favorite"]["note"] == "改备注"
    assert patched.json()["favorite"]["group_name"] == "快手菜"

    assert client.get("/api/recipes/favorites", headers=other_headers).json() == []
    assert client.patch(
        f"/api/recipes/favorites/{favorite_id}", headers=other_headers, json={"note": "偷改"}
    ).status_code == 404
    assert client.delete(f"/api/recipes/favorites/{favorite_id}", headers=other_headers).status_code == 404

    toggled = client.post("/api/recipes/1/favorite", headers=headers)
    assert toggled.status_code == 200
    assert toggled.json() == {"favorited": False, "favorite": None}
    assert client.get("/api/recipes/favorites", headers=headers).json() == []

    assert client.post(
        "/api/recipes/1/favorite", headers=headers, json={"favorite": False}
    ).json() == {"favorited": False, "favorite": None}
    assert client.post("/api/recipes/1/favorite", headers=headers, json={"favorite": True}).json()["favorited"] is True
    current = client.get("/api/recipes/favorites", headers=headers).json()[0]
    assert client.delete(f"/api/recipes/favorites/{current['id']}", headers=headers).status_code == 204
    assert client.get("/api/recipes/favorites", headers=headers).json() == []

    assert client.post("/api/recipes/999999/favorite", headers=headers).status_code == 404


def test_sqlite_migration_adds_favorite_note_and_group(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old-favorite.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE favorite (id INTEGER PRIMARY KEY, user_id INTEGER, "
            "recipe_id INTEGER, created_at DATETIME)"
        )
    init_db(engine)
    with engine.connect() as conn:
        columns = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(favorite)")]
        assert "note" in columns and "group_name" in columns


def test_favorite_groups_create_list_filter_and_delete(ctx) -> None:
    client, _engine = ctx
    headers, _user_id = _register(client, "收藏分组用户")
    created = client.post(
        "/api/recipes/favorites/groups", headers=headers, json={"name": " 快手菜 "}
    )
    assert created.status_code == 201
    assert "快手菜" in created.json()["groups"]
    assert client.post(
        "/api/recipes/favorites/groups", headers=headers, json={"name": "周末硬菜"}
    ).status_code == 201
    groups = client.get("/api/recipes/favorites/groups", headers=headers).json()
    assert [row["name"] for row in groups] == ["快手菜", "周末硬菜"]
    assert all(row["count"] == 0 for row in groups)

    favorite = client.post(
        "/api/recipes/1/favorite",
        headers=headers,
        json={"favorite": True, "group_name": "快手菜", "note": "工作日"},
    ).json()["favorite"]
    groups = client.get("/api/recipes/favorites/groups", headers=headers).json()
    assert next(row for row in groups if row["name"] == "快手菜")["count"] == 1

    assert client.delete(
        "/api/recipes/favorites/groups/快手菜", headers=headers
    ).status_code == 204
    assert client.get("/api/recipes/favorites?group=快手菜", headers=headers).json() == []
    assert "快手菜" not in [
        row["name"] for row in client.get("/api/recipes/favorites/groups", headers=headers).json()
    ]
    saved = client.get("/api/recipes/favorites", headers=headers).json()
    assert saved[0]["id"] == favorite["id"]
    assert saved[0]["group_name"] is None


def test_favorite_profile_and_favorite_first_recommendation(ctx) -> None:
    client, _engine = ctx
    headers, _user_id = _register(client, "收藏画像推荐用户")
    empty = client.get("/api/recipes/favorites/profile", headers=headers).json()
    assert empty["favorite_count"] == 0
    assert empty["favorite_ids"] == []
    assert "还没有收藏" in empty["summary"]
    for name in ("鸡蛋", "番茄"):
        assert client.post(
            "/api/pantry/items", headers=headers, json={"name": name, "quantity": 1, "unit": "份"}
        ).status_code in {200, 201}

    before = client.post(
        "/api/recipes/recommend", headers=headers, json={"limit": 5}
    ).json()["recommendations"]
    assert len(before) >= 2
    chosen = before[-1]
    chosen_id = chosen["recipe"]["id"]
    assert client.post(
        f"/api/recipes/{chosen_id}/favorite",
        headers=headers,
        json={"favorite": True, "note": "喜欢的口味"},
    ).status_code == 200

    profile = client.get("/api/recipes/favorites/profile", headers=headers).json()
    assert profile["favorite_count"] == 1
    assert profile["favorite_ids"] == [chosen_id]
    assert profile["top_flavors"] == chosen["recipe"]["flavor_tags"]
    assert profile["top_ingredients"]
    assert profile["summary"]

    after = client.post(
        "/api/recipes/recommend", headers=headers, json={"limit": 5}
    ).json()["recommendations"]
    assert after[0]["recipe"]["id"] == chosen_id
    assert after[0]["is_favorite"] is True
    assert "你收藏过的菜" in after[0]["reason"]
    assert len(after) == len(before)
    assert all(row["is_favorite"] is False for row in after[1:])
