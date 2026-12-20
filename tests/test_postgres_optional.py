"""可选：PostgreSQL 16 集成验收（需设置 FRIDGECHEF_TEST_POSTGRES_URL 指向专用测试库）。

未设置环境变量时整个模块跳过，不影响本地 SQLite 的默认测试。
本轮用 Docker postgres:16-alpine 实际跑过（见 docs/15 的记录）。
"""

from __future__ import annotations

import json
import os
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel

from app import models  # noqa: F401
from app.database import get_session, init_db, make_engine
from app.main import app
from app.models import ALL_TABLES
from app.services.rate_limit import (
    DatabaseFixedWindowLimiter,
    configure_rate_limit_engine,
    limiter,
)
from data.seed import seed_recipes

PG_URL = os.environ.get("FRIDGECHEF_TEST_POSTGRES_URL", "")
pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="未设置 FRIDGECHEF_TEST_POSTGRES_URL（PostgreSQL 可选集成）",
)
ROOT = Path(__file__).resolve().parent.parent


def _drop_everything(engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    SQLModel.metadata.drop_all(engine)


@pytest.fixture()
def pg_client(monkeypatch) -> Generator:
    engine = make_engine(PG_URL)
    _drop_everything(engine)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", PG_URL)
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    configure_rate_limit_engine(engine)
    try:
        with Session(engine) as session:
            seed_recipes(session)
        with TestClient(app) as client:
            yield client, engine
    finally:
        try:
            limiter.reset()
        finally:
            configure_rate_limit_engine(None)
            app.dependency_overrides.clear()
            _drop_everything(engine)
            engine.dispose()


def _haystack(row: dict) -> str:
    names = " ".join(
        str(item.get("name", "")) for item in row.get("ingredients", []) if isinstance(item, dict)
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


def test_postgres_upgrade_matches_metadata(pg_client) -> None:
    _, engine = pg_client
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "psycopg"
    inspector = inspect(engine)
    names = set(inspector.get_table_names())
    assert set(ALL_TABLES) <= names
    assert "alembic_version" in names
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        diffs = compare_metadata(MigrationContext.configure(conn), SQLModel.metadata)
    from app.database import ALEMBIC_HEAD_REVISION

    assert version == ALEMBIC_HEAD_REVISION
    assert diffs == []
    # 已升级的库再走 init_db（create_all + stamp 检查）是安全的。
    init_db(engine)


def test_postgres_search_scene_pagination_and_rate_limit(pg_client) -> None:
    client, engine = pg_client
    registered = client.post(
        "/api/auth/register", json={"username": "pg用户", "password": "secret123"}
    )
    assert registered.status_code == 201, registered.text
    headers = {"Authorization": "Bearer " + registered.json()["access_token"]}

    all_rows = client.get("/api/recipes", headers=headers, params={"limit": 200})
    assert all_rows.status_code == 200, all_rows.text
    everything = all_rows.json()
    assert len(everything) == 49

    # query：PostgreSQL 的 jsonb_array_elements_text 路径，结果与 Python 回退口径一致。
    query_hit = client.get(
        "/api/recipes", headers=headers, params={"query": "番茄", "limit": 200}
    )
    assert query_hit.status_code == 200, query_hit.text
    got_ids = [row["id"] for row in query_hit.json()]
    expected_ids = [row["id"] for row in everything if "番茄" in _haystack(row)]
    assert got_ids == expected_ids and got_ids

    # scene：meal_scenes OR tags 的 JSON 包含判断。
    scene_hit = client.get(
        "/api/recipes", headers=headers, params={"scene": "早餐", "limit": 200}
    )
    assert scene_hit.status_code == 200, scene_hit.text
    scene_rows = scene_hit.json()
    assert scene_rows
    for row in scene_rows:
        assert "早餐" in (row["meal_scenes"] or []) or "早餐" in (row["tags"] or [])
    assert len(scene_rows) == sum(
        1 for row in everything if "早餐" in (row["meal_scenes"] or []) or "早餐" in (row["tags"] or [])
    )

    # cuisine + 中文 difficulty 归一 + max_time。
    simple = client.get(
        "/api/recipes",
        headers=headers,
        params={"difficulty": "简单", "cuisine": "川菜", "max_time": 120, "limit": 200},
    )
    assert simple.status_code == 200, simple.text
    for row in simple.json():
        assert row["difficulty"] == "easy"
        assert "川菜" in row["cuisine"]
        assert row["time_minutes"] <= 120

    # LIMIT/OFFSET 在 PostgreSQL 侧生效：两页不重叠、大小正确。
    page1 = client.get("/api/recipes", headers=headers, params={"limit": 3, "offset": 0}).json()
    page2 = client.get("/api/recipes", headers=headers, params={"limit": 3, "offset": 3}).json()
    assert len(page1) == 3 and len(page2) == 3
    assert set(row["id"] for row in page1).isdisjoint(row["id"] for row in page2)

    # 共享限流在 PostgreSQL 上走 postgresql INSERT ... ON CONFLICT 原子计数。
    db_limiter = DatabaseFixedWindowLimiter(
        lambda: engine, clock=lambda: 1_700_000_000.0
    )
    results = [
        db_limiter.hit("pg:rate", limit=2, window_seconds=60)[0] for _ in range(3)
    ]
    assert results == [True, True, False]
    db_limiter.reset()

    # 一个写接口走通：加冰箱食材并回读。
    added = client.post("/api/pantry/items", headers=headers, json={"name": "番茄", "unit": "个"})
    assert added.status_code == 201, added.text
    listed = client.get("/api/pantry/items", headers=headers)
    assert listed.status_code == 200
    assert json.loads(listed.text)[0]["name"] == "番茄"


def test_postgres_old_0005_upgrade_preserves_data_and_requires_real_migration(monkeypatch) -> None:
    """真实 PostgreSQL 旧库：init_db 必须 fail-fast，alembic 0005→0007 加列/表且旧数据不丢。"""
    from sqlalchemy import inspect, text

    engine = make_engine(PG_URL)
    _drop_everything(engine)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", PG_URL)
    cfg = Config(str(ROOT / "alembic.ini"))
    try:
        command.upgrade(cfg, "0005_step_images")
        now = datetime.now(UTC)
        with engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "user" (username,password_hash,created_at,profile_direction,token_version) '
                    "VALUES (:name,'hash',:now,'healthy',0)"
                ),
                {"name": "pg_old_0005", "now": now},
            )
            uid = conn.execute(text('SELECT id FROM "user" WHERE username=:name'), {"name": "pg_old_0005"}).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO meal_log (user_id,dish_name,source,meal_type,servings,eaten_at,calories_kcal,protein_g) "
                    "VALUES (:uid,'旧库餐','manual','lunch',1,:now,500,20)"
                ),
                {"uid": uid, "now": now},
            )

        # 不能仅靠 create_all/stamp 越过 0006/0007；必须提示执行真实迁移。
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            init_db(engine)

        command.upgrade(cfg, "head")
        insp = inspect(engine)
        user_cols = {c["name"] for c in insp.get_columns("user")}
        meal_cols = {c["name"] for c in insp.get_columns("meal_log")}
        food_cols = {c["name"] for c in insp.get_columns("food_nutrition")}
        assert {"chronic_tags", "training_days_per_week"} <= user_cols
        assert {"risk_flags", "carbs_g", "sodium_mg", "purine_mg"} <= meal_cols
        assert "source" in food_cols
        assert {"food_nutrition", "exercise_log"} <= set(insp.get_table_names())
        with engine.connect() as conn:
            assert conn.execute(text("SELECT dish_name, calories_kcal FROM meal_log")).one() == ("旧库餐", 500)
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        from app.database import ALEMBIC_HEAD_REVISION

        assert version == ALEMBIC_HEAD_REVISION
        # 降级后旧数据仍保留、新列/新表移除；再升级可重复执行。
        command.downgrade(cfg, "0005_step_images")
        insp = inspect(engine)
        assert "chronic_tags" not in {c["name"] for c in insp.get_columns("user")}
        assert "food_nutrition" not in insp.get_table_names()
        with engine.connect() as conn:
            assert conn.execute(text("SELECT dish_name FROM meal_log")).one() == ("旧库餐",)
        command.upgrade(cfg, "head")
    finally:
        _drop_everything(engine)
        engine.dispose()
