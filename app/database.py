"""数据库连接、建表与会话依赖（T-08）。"""

import json
import os
import sqlite3
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel

from app.config import settings

# 与 migrations/versions/ 下的 revision 对应。
ALEMBIC_BASELINE_REVISION = "0001_baseline"
ALEMBIC_HEAD_REVISION = "0018_chat_recommendations"
ALEMBIC_PRIOR_REVISIONS = {
    ALEMBIC_BASELINE_REVISION,
    "0002_audit_event",
    "0003_adaptive_tdee",
    "0004_ai_quota_reservation",
    "0005_step_images",
    "0006_sdd_full_coverage",
    "0007_hardening",
    "0008_user_memory",
    "0009_sensitive_consent",
    "0010_memory_toggle",
    "0011_conversations",
    "0012_protein_preference",
    "0013_workout_habit",
    "0014_workout_reminder_scope",
    "0015_medical_reminder_scope",
    "0016_medical_action_loop",
    "0017_chat_meal_plan_artifact",
}


def normalize_database_url(url: str) -> str:
    """postgresql://... 默认改用 psycopg3 驱动（requirements 里装的是 psycopg[binary]）。"""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def _ensure_sqlite_dir(database_url: str) -> None:
    """sqlite:///data/fridgechef.db 这种相对路径，先把目录建出来。"""
    if database_url.startswith("sqlite:///") and ":memory:" not in database_url:
        Path(database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)


def make_engine(database_url: str | None = None) -> Engine:
    url = normalize_database_url(database_url or settings.database_url)
    _ensure_sqlite_dir(url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine_kwargs: dict = {}
    if url.startswith("postgresql"):
        # 长连接可能被数据库回收：取连接前 ping 一下。
        engine_kwargs["pool_pre_ping"] = True
    target_engine = create_engine(url, connect_args=connect_args, **engine_kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(target_engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.execute("PRAGMA secure_delete=ON")
                if ":memory:" not in url:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
            finally:
                cursor.close()

    return target_engine


engine = make_engine()


@contextmanager
def _sqlite_init_lock(target_engine: Engine) -> Generator[None, None, None]:
    """SQLite 文件库的跨进程 init_db 互斥锁（多 worker 同时启动会抢 DDL 锁）。

    用数据库旁的 <db>.init.lock 文件；Windows 用 msvcrt.locking，其它平台用 fcntl.flock。
    拿不到锁最多等 60s；内存库 / 非 SQLite 不锁。
    """
    if target_engine.dialect.name != "sqlite":
        yield
        return
    db_path = target_engine.url.database
    if not db_path or db_path == ":memory:":
        yield
        return
    lock_path = Path(str(db_path) + ".init.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + 60.0
    try:
        if os.name == "nt":
            import msvcrt

            # msvcrt 的 typeshed 存根带平台保护，Linux 上检查时属性不可见；运行期仅在 nt 分支导入。
            msvcrt_module = cast(Any, msvcrt)
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt_module.locking(fd, msvcrt_module.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt_module.locking(fd, msvcrt_module.LK_UNLCK, 1)
        else:
            import fcntl

            # fcntl 的 typeshed 存根带平台保护，Windows 上检查时属性不可见；运行期仅在非 nt 分支导入。
            fcntl_module = cast(Any, fcntl)
            while True:
                try:
                    fcntl_module.flock(fd, fcntl_module.LOCK_EX | fcntl_module.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
            try:
                yield
            finally:
                fcntl_module.flock(fd, fcntl_module.LOCK_UN)
    finally:
        os.close(fd)


def init_db(target_engine: Engine | None = None) -> None:
    """建表；导入 models 让 SQLModel.metadata 知道全部表。

    多 worker 同时启动时用 SQLite 文件锁串行化（否则并发 DDL 会 database is locked）。
    """
    from app import models  # noqa: F401

    target = target_engine or engine
    with _sqlite_init_lock(target):
        SQLModel.metadata.create_all(target)
        if target.dialect.name == "sqlite":
            _migrate_sqlite(target)
            from app.services.conversations import backfill_legacy_conversations

            backfill_legacy_conversations(target)
            _rebuild_sqlite_user_autoincrement(target)
        ensure_alembic_version(target, allow_prior_stamp=target.dialect.name == "sqlite")


def ensure_alembic_version(target_engine: Engine, *, allow_prior_stamp: bool = False) -> None:
    """给 create_all 建出来的库对齐 alembic_version（stamp 成当前 head）。

    - 没有版本表 / 空表：写 head（init_db 的 create_all 已把所有表建好了）；
    - 仅 SQLite 启动补列路径允许把旧 revision 推进到 head（因为 `_migrate_sqlite`
      已同步补了列和表）；
    - 其它数据库（PostgreSQL 等）若已有旧 revision 绝不能只改版本号：
      必须 fail-fast 提示运行 `alembic upgrade head`，由真实迁移补列；
    - 已有其它修订号（未来升级过的库）：不动。
    这样 `alembic upgrade head` 对新库/老库都是安全的，不会重复 CREATE TABLE。
    """
    names = set(inspect(target_engine).get_table_names())
    if "alembic_version" not in names:
        with target_engine.begin() as conn:
            conn.exec_driver_sql(
                "CREATE TABLE alembic_version ("
                "version_num VARCHAR(32) NOT NULL, "
                "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
            )
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                {"rev": ALEMBIC_HEAD_REVISION},
            )
        return
    with target_engine.begin() as conn:
        row = conn.execute(text("SELECT version_num FROM alembic_version")).first()
        if row is None:
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                {"rev": ALEMBIC_HEAD_REVISION},
            )
        elif row[0] in ALEMBIC_PRIOR_REVISIONS:
            if not allow_prior_stamp:
                raise RuntimeError(
                    f"数据库结构版本为 {row[0]}，低于当前代码要求的 {ALEMBIC_HEAD_REVISION}。"
                    "请先执行 `alembic upgrade head` 完成真实结构迁移，不要继续启动。"
                )
            conn.execute(
                text("UPDATE alembic_version SET version_num=:rev"),
                {"rev": ALEMBIC_HEAD_REVISION},
            )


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
        if "sensitive_consent_version" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN sensitive_consent_version VARCHAR"
            )
        if "sensitive_consent_at" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN sensitive_consent_at DATETIME"
            )
        if "memory_enabled" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN memory_enabled BOOLEAN NOT NULL DEFAULT 1"
            )
        if "prefer_high_quality_protein" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN prefer_high_quality_protein BOOLEAN NOT NULL DEFAULT 1"
            )
        if "tdee_confidence" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN tdee_confidence VARCHAR"
            )
        if "favorite_groups" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN favorite_groups JSON DEFAULT '[]'"
            )
        if "chronic_tags" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN chronic_tags JSON DEFAULT '[]'"
            )
        if "training_days_per_week" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN training_days_per_week INTEGER"
            )
        recipe_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(recipe)").fetchall()
        }
        if "step_images" not in recipe_columns:
            conn.exec_driver_sql(
                "ALTER TABLE recipe ADD COLUMN step_images JSON DEFAULT '[]'"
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
        meal_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(meal_log)").fetchall()
        }
        meal_additions = {
            "weight_g": "REAL",
            "carbs_g": "REAL DEFAULT 0",
            "fat_g": "REAL DEFAULT 0",
            "fiber_g": "REAL DEFAULT 0",
            "added_sugar_g": "REAL DEFAULT 0",
            "sodium_mg": "REAL",
            "gi_value": "INTEGER",
            "purine_level": "VARCHAR",
            "purine_mg": "REAL",
            "image_url": "TEXT",
            "food_groups": "JSON DEFAULT '[]'",
            "risk_flags": "JSON DEFAULT '[]'",
        }
        for name, ddl_type in meal_additions.items():
            if name not in meal_columns:
                conn.exec_driver_sql(
                    f"ALTER TABLE meal_log ADD COLUMN {name} {ddl_type}"
                )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_meal_log_user_eaten_at ON meal_log (user_id, eaten_at)"
        )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_exercise_log_user_logged_at ON exercise_log (user_id, logged_at)"
        )
        food_cols = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(food_nutrition)").fetchall()
        }
        if "source" not in food_cols:
            conn.exec_driver_sql(
                "ALTER TABLE food_nutrition ADD COLUMN source VARCHAR DEFAULT '本地估算（课程演示近似值，非权威成分表）'"
            )
        chat_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(chat_message)").fetchall()
        }
        if "conversation_id" not in chat_columns:
            conn.exec_driver_sql("ALTER TABLE chat_message ADD COLUMN conversation_id INTEGER")
        if "meal_plan" not in chat_columns:
            conn.exec_driver_sql("ALTER TABLE chat_message ADD COLUMN meal_plan JSON")
        if "recommendations" not in chat_columns:
            conn.exec_driver_sql(
                "ALTER TABLE chat_message ADD COLUMN recommendations JSON"
            )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_chat_message_conversation_id "
            "ON chat_message (conversation_id)"
        )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_conversation_user_id ON conversation (user_id)"
        )
        workout_columns = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info(workout_preference)").fetchall()
        }
        if workout_columns and "archived_at" not in workout_columns:
            conn.exec_driver_sql("ALTER TABLE workout_preference ADD COLUMN archived_at DATETIME")


def _rebuild_sqlite_user_autoincrement(target_engine: Engine) -> None:
    """旧 SQLite 的 user 表没有 AUTOINCREMENT 时原地重建，防止删号后主键/旧令牌错配。

    历史已删除的最大 id 无法从旧表得知，重建后把序列下限抬到 1000 万；已有账号 id 不变。
    """
    db_path = target_engine.url.database
    if not db_path or db_path == ":memory:":
        return
    conn = sqlite3.connect(db_path, timeout=30, isolation_level=None)
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='user'"
        ).fetchone()
        if not row or not row[0] or "AUTOINCREMENT" in row[0].upper():
            return
        from sqlalchemy import MetaData
        from sqlalchemy.schema import CreateTable

        from app.models import User

        new_table = cast(Any, User).__table__.to_metadata(MetaData(), name="user__new")
        create_sql = str(CreateTable(new_table).compile(dialect=target_engine.dialect))
        old_cols = [item[1] for item in conn.execute("PRAGMA table_info(user)").fetchall()]
        old_set = set(old_cols)
        fallback_sql = {
            "created_at": "CURRENT_TIMESTAMP",
            "profile_direction": "'healthy'",
            "token_version": "0",
        }
        target_cols: list[str] = []
        select_exprs: list[str] = []
        for column in new_table.columns:
            name = column.name
            quoted_name = '"' + name.replace('"', '""') + '"'
            if name in old_set:
                target_cols.append(quoted_name)
                select_exprs.append(quoted_name)
            elif not column.nullable and name in fallback_sql:
                target_cols.append(quoted_name)
                select_exprs.append(fallback_sql[name])
        quoted_targets = ", ".join(target_cols)
        quoted_selects = ", ".join(select_exprs)
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DROP TABLE IF EXISTS user__new")
            conn.execute(create_sql)
            conn.execute(f"INSERT INTO user__new ({quoted_targets}) SELECT {quoted_selects} FROM user")
            conn.execute("DROP TABLE user")
            conn.execute("ALTER TABLE user__new RENAME TO user")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_user_username ON user (username)"
            )
            max_id = conn.execute("SELECT COALESCE(MAX(id),0) FROM user").fetchone()[0]
            seq_floor = max(int(max_id), 10_000_000)
            conn.execute("DELETE FROM sqlite_sequence WHERE name='user'")
            conn.execute(
                "INSERT INTO sqlite_sequence(name,seq) VALUES ('user',?)",
                (seq_floor,),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def get_session() -> Generator[Session, None, None]:
    """FastAPI 依赖：请求结束后自动关 session。"""
    with Session(engine) as session:
        yield session
