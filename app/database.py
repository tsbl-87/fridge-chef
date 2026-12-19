"""数据库连接、建表与会话依赖（T-08）。"""

from collections.abc import Generator
import json
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel

from app.config import settings


def _ensure_sqlite_dir(database_url: str) -> None:
    """sqlite:///data/fridgechef.db 这种相对路径，先把目录建出来。"""
    if database_url.startswith("sqlite:///") and ":memory:" not in database_url:
        Path(database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)


def make_engine(database_url: str | None = None) -> Engine:
    url = database_url or settings.database_url
    _ensure_sqlite_dir(url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    target_engine = create_engine(url, connect_args=connect_args)
    if url.startswith("sqlite"):

        @event.listens_for(target_engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                if ":memory:" not in url:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
            finally:
                cursor.close()

    return target_engine


engine = make_engine()


def init_db(target_engine: Engine | None = None) -> None:
    """建表；导入 models 让 SQLModel.metadata 知道全部表。"""
    from app import models  # noqa: F401

    target = target_engine or engine
    SQLModel.metadata.create_all(target)
    if target.dialect.name == "sqlite":
        _migrate_sqlite(target)


def _migrate_sqlite(target_engine: Engine) -> None:
    """轻量补列：老 SQLite 库补 fitness_goals / profile_direction，并回填旧目标。"""
    with target_engine.begin() as conn:
        columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(user)").fetchall()
        }
        if "fitness_goals" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN fitness_goals JSON DEFAULT '[]'"
            )
        if "profile_direction" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN profile_direction VARCHAR DEFAULT 'healthy'"
            )
        if "fitness_scene" not in columns:
            conn.exec_driver_sql("ALTER TABLE user ADD COLUMN fitness_scene VARCHAR")
        if "dietary_restrictions" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN dietary_restrictions JSON DEFAULT '[]'"
            )
        if "medical_notes" not in columns:
            conn.exec_driver_sql("ALTER TABLE user ADD COLUMN medical_notes TEXT")
        if "token_version" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN token_version INTEGER DEFAULT 0"
            )
        if "favorite_groups" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN favorite_groups JSON DEFAULT '[]'"
            )
        rows = conn.execute(
            text(
                "SELECT id, goal FROM user "
                "WHERE goal IS NOT NULL AND goal != 'maintain' "
                "AND (fitness_goals IS NULL OR fitness_goals = '[]')"
            )
        ).fetchall()
        for user_id, goal in rows:
            conn.execute(
                text("UPDATE user SET fitness_goals = :goals WHERE id = :id"),
                {"goals": json.dumps([goal]), "id": user_id},
            )
        conn.exec_driver_sql(
            "UPDATE user SET profile_direction = 'fitness' "
            "WHERE (profile_direction IS NULL OR profile_direction = 'healthy') "
            "AND fitness_goals IS NOT NULL AND fitness_goals != '[]'"
        )
        favorite_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(favorite)").fetchall()
        }
        if "note" not in favorite_columns:
            conn.exec_driver_sql("ALTER TABLE favorite ADD COLUMN note TEXT DEFAULT ''")
        if "group_name" not in favorite_columns:
            conn.exec_driver_sql("ALTER TABLE favorite ADD COLUMN group_name VARCHAR")
        recipe_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(recipe)").fetchall()
        }
        if "cuisine" not in recipe_columns:
            conn.exec_driver_sql("ALTER TABLE recipe ADD COLUMN cuisine VARCHAR DEFAULT ''")
        if "meal_scenes" not in recipe_columns:
            conn.exec_driver_sql("ALTER TABLE recipe ADD COLUMN meal_scenes JSON DEFAULT '[]'")


def get_session() -> Generator[Session, None, None]:
    """FastAPI 依赖：请求结束后自动关 session。"""
    with Session(engine) as session:
        yield session
