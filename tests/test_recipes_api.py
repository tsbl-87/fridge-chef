"""T-17 验收：菜谱 list / detail / recommend（AC-03）。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import Recipe
from app.routers.recipes import _filter_recipes_in_python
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


def _register(client: TestClient, username: str = "龙") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _add_pantry(client: TestClient, headers: dict[str, str], *names: str) -> None:
    for name in names:
        assert client.post("/api/pantry/items", headers=headers, json={"name": name}).status_code == 201


def test_list_and_detail_need_auth(ctx) -> None:
    client, _ = ctx
    assert client.get("/api/recipes").status_code == 401
    assert client.get("/api/recipes/1").status_code == 401


def test_list_and_detail(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    listed = client.get("/api/recipes", headers=headers)
    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) >= 30
    assert rows[0]["title"] == "番茄炒蛋"
    assert len(rows[0]["steps"]) >= 2
    page = client.get("/api/recipes?limit=2&offset=1", headers=headers).json()
    assert page == rows[1:3]

    one = client.get(f"/api/recipes/{rows[0]['id']}", headers=headers)
    assert one.status_code == 200
    assert one.json()["title"] == "番茄炒蛋"
    assert client.get("/api/recipes/999999", headers=headers).status_code == 404

    searched = client.get("/api/recipes?query=番茄", headers=headers)
    assert searched.status_code == 200
    assert len(searched.json()) >= 1
    assert all("番茄" in (r["title"] + r["description"] + str(r["ingredients"])) for r in searched.json())

    fast = client.get("/api/recipes?max_time=10", headers=headers)
    assert all(r["time_minutes"] <= 10 for r in fast.json())


def test_list_filters_match_python_semantics_and_paginate_in_sql(ctx) -> None:
    client, engine = ctx
    headers = _register(client, username="过滤测试")
    all_rows = client.get("/api/recipes", headers=headers).json()

    def haystack(row: dict) -> str:
        names = " ".join(
            str(item.get("name", "")) for item in row.get("ingredients", [])
            if isinstance(item, dict)
        )
        return " ".join([
            row.get("title") or "",
            row.get("description") or "",
            " ".join(row.get("tags") or []),
            " ".join(row.get("flavor_tags") or []),
            row.get("cuisine") or "",
            " ".join(row.get("meal_scenes") or []),
            names,
        ]).lower()

    for query in ("番茄", "鸡蛋", "鸡"):
        expected = [row["id"] for row in all_rows if query.lower() in haystack(row)]
        actual = client.get("/api/recipes", headers=headers, params={"query": query})
        assert actual.status_code == 200
        assert [row["id"] for row in actual.json()] == expected

    for params in (
        {"max_time": 10},
        {"cuisine": "家常菜"},
        {"scene": "早餐"},
        {"difficulty": "简单"},
        {"difficulty": "easy"},
    ):
        response = client.get("/api/recipes", headers=headers, params=params)
        assert response.status_code == 200
        expected = all_rows
        if "max_time" in params:
            expected = [row for row in expected if row["time_minutes"] <= params["max_time"]]
        if "cuisine" in params:
            expected = [row for row in expected if params["cuisine"] in (row.get("cuisine") or "")]
        if "scene" in params:
            expected = [
                row for row in expected
                if params["scene"] in (row.get("meal_scenes") or [])
                or params["scene"] in (row.get("tags") or [])
            ]
        if "difficulty" in params:
            normalized = {"简单": "easy", "中等": "medium"}.get(
                params["difficulty"], params["difficulty"].lower()
            )
            expected = [row for row in expected if row.get("difficulty", "").lower() == normalized]
        assert [row["id"] for row in response.json()] == [row["id"] for row in expected], params

    # 分页必须在 SQL 中完成，而不是取回全部行后仅切片响应。
    seen: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        seen.append(statement.upper())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        page = client.get(
            "/api/recipes", headers=headers, params={"limit": 2, "offset": 1}
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert page.status_code == 200
    assert [row["id"] for row in page.json()] == [row["id"] for row in all_rows[1:3]]
    assert any("FROM RECIPE" in sql and "LIMIT" in sql and "OFFSET" in sql for sql in seen)


def test_python_filter_fallback_remains_behaviorally_identical(ctx) -> None:
    client, _ = ctx
    headers = _register(client, username="回退测试")
    all_rows = client.get("/api/recipes", headers=headers).json()
    rows = [Recipe.model_validate(row) for row in all_rows]
    params = {
        "query": "蛋",
        "max_time": 30,
        "cuisine": "家常菜",
        "scene": "早餐",
        "difficulty": "简单",
        "limit": 1,
        "offset": 0,
    }
    sql_path = client.get("/api/recipes", headers=headers, params=params).json()
    fallback = _filter_recipes_in_python(rows, **params)
    assert [row.id for row in fallback] == [row["id"] for row in sql_path]


def test_recommend_empty_pantry_400(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    response = client.post("/api/recipes/recommend", headers=headers, json={})
    assert response.status_code == 400
    assert "先添加食材" in response.json()["detail"]


def test_recommend_returns_three(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _add_pantry(client, headers, "番茄", "鸡蛋")
    response = client.post("/api/recipes/recommend", headers=headers, json={"limit": 3})
    assert response.status_code == 200
    body = response.json()
    assert body["engine"] == "rule"
    recs = body["recommendations"]
    assert len(recs) == 3
    for rec in recs:
        assert "recipe" in rec and "match_score" in rec
        assert "matched_ingredients" in rec and "missing_ingredients" in rec
        assert rec["recipe"]["time_minutes"] > 0
    assert recs[0]["match_score"] == 1.0
    assert recs[0]["recipe"]["title"] == "西红柿蛋花汤"


def test_recommend_max_time(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _add_pantry(client, headers, "番茄", "鸡蛋")
    response = client.post(
        "/api/recipes/recommend", headers=headers, json={"max_time_minutes": 10}
    )
    assert response.status_code == 200
    assert all(r["recipe"]["time_minutes"] <= 10 for r in response.json()["recommendations"])


def test_recommend_extra_not_written_to_pantry(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _add_pantry(client, headers, "鸡蛋")
    response = client.post(
        "/api/recipes/recommend",
        headers=headers,
        json={"extra_ingredients": ["牛肉", "土豆"], "limit": 5},
    )
    assert response.status_code == 200
    recs = response.json()["recommendations"]
    assert recs and recs[0]["recipe"]["title"] == "红烧牛肉"
    assert any("牛肉" in r["recipe"]["title"] for r in recs)
    names = [r["name"] for r in client.get("/api/pantry/items", headers=headers).json()]
    assert names == ["鸡蛋"]


def test_goal_and_allergen(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    _add_pantry(client, headers, "花生米")
    response = client.post(
        "/api/recipes/recommend",
        headers=headers,
        json={"goal": "gain_muscle", "limit": 3},
    )
    assert response.status_code == 200
    # 无过敏原时，高蛋白目标菜能出现
    assert response.json()["recommendations"]
    # 非法 goal → 422
    bad = client.post("/api/recipes/recommend", headers=headers, json={"goal": "not-a-goal"})
    assert bad.status_code == 422


def test_custom_recipe_is_private(ctx) -> None:
    client, engine = ctx
    headers_a = _register(client, "用户A")
    headers_b = _register(client, "用户B")
    with Session(engine) as session:
        custom = Recipe(
            title="用户A的私房菜", ingredients=[{"name": "鸡蛋", "amount": "1", "unit": "个"}],
            steps=["一", "二"], owner_id=1, is_custom=True, source="ai",
        )
        session.add(custom)
        session.commit()
        session.refresh(custom)
        custom_id = custom.id

    assert client.get(f"/api/recipes/{custom_id}", headers=headers_a).status_code == 200
    assert client.get(f"/api/recipes/{custom_id}", headers=headers_b).status_code == 404
    assert all(r["id"] != custom_id for r in client.get("/api/recipes", headers=headers_b).json())
