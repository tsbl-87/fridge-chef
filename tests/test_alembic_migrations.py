"""T-122：Alembic 迁移基线（SQLite 本地）— 与 init_db 的 schema 对齐。"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlmodel import SQLModel

from app import models  # noqa: F401
from app.database import (
    ALEMBIC_BASELINE_REVISION,
    ALEMBIC_HEAD_REVISION,
    init_db,
    make_engine,
)

ROOT = Path(__file__).resolve().parent.parent


def _config() -> Config:
    return Config(str(ROOT / "alembic.ini"))


@pytest.fixture()
def alembic_url(tmp_path, monkeypatch) -> str:
    url = "sqlite:///" + (tmp_path / "alembic.db").as_posix()
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    return url


def _schema(engine) -> dict:
    inspector = inspect(engine)
    return {
        table: [
            (column["name"], str(column["type"]), column["nullable"])
            for column in sorted(inspector.get_columns(table), key=lambda c: c["name"])
        ]
        for table in sorted(inspector.get_table_names())
    }


def test_single_head_and_baseline_chain() -> None:
    script = ScriptDirectory.from_config(_config())
    assert script.get_heads() == [ALEMBIC_HEAD_REVISION]
    baseline = script.get_revision(ALEMBIC_BASELINE_REVISION)
    head = script.get_revision(ALEMBIC_HEAD_REVISION)
    assert baseline.down_revision is None
    assert script.get_revision("0002_audit_event").down_revision == ALEMBIC_BASELINE_REVISION
    assert script.get_revision("0003_adaptive_tdee").down_revision == "0002_audit_event"
    assert script.get_revision("0004_ai_quota_reservation").down_revision == "0003_adaptive_tdee"
    assert script.get_revision("0005_step_images").down_revision == "0004_ai_quota_reservation"
    assert head.down_revision == "0017_chat_meal_plan_artifact"
    assert script.get_revision("0018_chat_recommendations").down_revision == "0017_chat_meal_plan_artifact"
    assert script.get_revision("0017_chat_meal_plan_artifact").down_revision == "0016_medical_action_loop"
    assert script.get_revision("0016_medical_action_loop").down_revision == "0015_medical_reminder_scope"
    assert script.get_revision("0015_medical_reminder_scope").down_revision == "0014_workout_reminder_scope"
    assert script.get_revision("0014_workout_reminder_scope").down_revision == "0013_workout_habit"
    assert script.get_revision("0013_workout_habit").down_revision == "0012_protein_preference"
    assert script.get_revision("0012_protein_preference").down_revision == "0011_conversations"
    assert script.get_revision("0011_conversations").down_revision == "0010_memory_toggle"
    assert script.get_revision("0010_memory_toggle").down_revision == "0009_sensitive_consent"
    assert script.get_revision("0009_sensitive_consent").down_revision == "0008_user_memory"
    assert script.get_revision("0008_user_memory").down_revision == "0007_hardening"
    assert script.get_revision("0007_hardening").down_revision == "0006_sdd_full_coverage"
    revisions = [revision.revision for revision in script.walk_revisions("base", "heads")]
    assert revisions[-1] == ALEMBIC_BASELINE_REVISION
    assert ALEMBIC_HEAD_REVISION in revisions


def test_upgrade_head_matches_init_db_and_downgrade_roundtrip(alembic_url, tmp_path) -> None:
    cfg = _config()
    command.upgrade(cfg, "head")
    upgraded = make_engine(alembic_url)
    other = make_engine("sqlite:///" + (tmp_path / "init.db").as_posix())
    init_db(other)
    assert _schema(upgraded) == _schema(other)

    with upgraded.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == ALEMBIC_HEAD_REVISION

    command.downgrade(cfg, "base")
    names = set(inspect(upgraded).get_table_names())
    assert "user" not in names and "recipe" not in names and "refresh_token" not in names
    assert "audit_event" not in names
    assert "ai_quota_reservation" not in names and "ai_quota_lock" not in names
    command.upgrade(cfg, "head")
    assert "user" in set(inspect(upgraded).get_table_names())


def test_init_db_stamps_baseline_and_never_overwrites_existing_version(tmp_path, monkeypatch) -> None:
    url = "sqlite:///" + (tmp_path / "stamped.db").as_posix()
    engine = make_engine(url)
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )

    # 模拟没有版本表的老库（之前 create_all 建出来的）：init_db 会补上 head stamp。
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE alembic_version")
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )

    # 已有别的修订号（比如未来升级过）时绝不覆盖。
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num='9999_future'"))
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            "9999_future"
        )

    # 把版本号恢复成真实基线后，已 stamp 的库上 upgrade head 是安全 no-op。
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num=:rev"), {"rev": ALEMBIC_BASELINE_REVISION})
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    command.upgrade(_config(), "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )


@pytest.mark.parametrize(
    "pre_revision",
    ["0001_baseline", "0002_audit_event", "versionless"],
)
def test_init_db_upgrades_old_sqlite_tdee_confidence(
    tmp_path, monkeypatch, pre_revision
) -> None:
    """旧 SQLite 库必须真的补上 tdee_confidence，不能只把版本号 stamp 到 head。"""
    url = "sqlite:///" + (tmp_path / "old.db").as_posix()
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    cfg = _config()
    command.upgrade(cfg, "0002_audit_event" if pre_revision == "versionless" else pre_revision)
    old_engine = make_engine(url)
    if pre_revision == "versionless":
        with old_engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE alembic_version")
    assert "tdee_confidence" not in {
        column["name"] for column in inspect(old_engine).get_columns("user")
    }
    init_db(old_engine)
    assert "tdee_confidence" in {
        column["name"] for column in inspect(old_engine).get_columns("user")
    }
    with old_engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )
    from sqlmodel import Session, select

    from app.models import User

    with Session(old_engine) as session:
        assert session.exec(select(User)).all() == []
    old_engine.dispose()


def test_init_db_upgrades_0003_with_quota_tables(tmp_path, monkeypatch) -> None:
    url = "sqlite:///" + (tmp_path / "old-quota.db").as_posix()
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    command.upgrade(_config(), "0003_adaptive_tdee")
    engine = make_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert "ai_quota_reservation" not in tables and "ai_quota_lock" not in tables
    init_db(engine)
    tables = set(inspect(engine).get_table_names())
    assert "ai_quota_reservation" in tables and "ai_quota_lock" in tables
    assert "step_images" in {column["name"] for column in inspect(engine).get_columns("recipe")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )
    engine.dispose()


def test_init_db_upgrades_0004_with_step_images(tmp_path, monkeypatch) -> None:
    url = "sqlite:///" + (tmp_path / "old-step-images.db").as_posix()
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    command.upgrade(_config(), "0004_ai_quota_reservation")
    engine = make_engine(url)
    assert "step_images" not in {column["name"] for column in inspect(engine).get_columns("recipe")}
    init_db(engine)
    assert "step_images" in {column["name"] for column in inspect(engine).get_columns("recipe")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )
    engine.dispose()


def test_init_db_upgrades_0016_adds_chat_meal_plan_column(tmp_path, monkeypatch) -> None:
    url = "sqlite:///" + (tmp_path / "old-chat-plan.db").as_posix()
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    command.upgrade(_config(), "0016_medical_action_loop")
    engine = make_engine(url)
    before = {column["name"] for column in inspect(engine).get_columns("chat_message")}
    assert "meal_plan" not in before
    init_db(engine)
    after = {column["name"] for column in inspect(engine).get_columns("chat_message")}
    assert "meal_plan" in after
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )
    engine.dispose()


def test_init_db_upgrades_0017_adds_chat_recommendations_column(tmp_path, monkeypatch) -> None:
    url = "sqlite:///" + (tmp_path / "old-chat-recommendations.db").as_posix()
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    command.upgrade(_config(), "0017_chat_meal_plan_artifact")
    engine = make_engine(url)
    before = {column["name"] for column in inspect(engine).get_columns("chat_message")}
    assert "recommendations" not in before
    init_db(engine)
    after = {column["name"] for column in inspect(engine).get_columns("chat_message")}
    assert "recommendations" in after
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            ALEMBIC_HEAD_REVISION
        )
    engine.dispose()


def test_offline_sql_generation_contains_create_table(alembic_url) -> None:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        command.upgrade(_config(), "head", sql=True)
    sql = buffer.getvalue()
    assert "CREATE TABLE user" in sql
    assert "CREATE TABLE refresh_token" in sql
    assert "CREATE TABLE rate_limit_bucket" in sql
    assert "CREATE TABLE audit_event" in sql
    assert "CREATE TABLE ai_quota_reservation" in sql
    assert "CREATE TABLE ai_quota_lock" in sql
    assert "alembic_version" in sql


def test_model_metadata_drives_autogenerate() -> None:
    """baseline 由 SQLModel.metadata 生成；这里防止 metadata 漏表。"""
    expected = {
        "user", "pantry_item", "recipe", "favorite", "shopping_item", "reminder",
        "cook_history", "chat_message", "meal_log", "weight_log", "recipe_rating",
        "revoked_token", "refresh_token", "rate_limit_bucket", "ai_usage_record",
        "audit_event", "ai_quota_reservation", "ai_quota_lock",
        "food_nutrition", "exercise_log", "user_memory",
        "conversation",
        "workout_preference", "workout_checkin",
        "medical_preference",
        "medical_action_checkin",
    }
    assert set(SQLModel.metadata.tables) == expected
