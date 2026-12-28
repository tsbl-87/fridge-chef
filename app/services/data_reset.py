"""一次性维护：清空业务数据（默认数据与线上账号）并留下幂等标记。"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import SQLModel

from app.database import engine, init_db

MARKER_TABLE = "maintenance_marker"
PURGE_ALL_KEY = "purge-all-data-v1"


def _ensure_marker_table(target: Engine) -> None:
    with target.begin() as connection:
        connection.exec_driver_sql(
            f"CREATE TABLE IF NOT EXISTS {MARKER_TABLE} ("
            "key VARCHAR(128) PRIMARY KEY, "
            "value VARCHAR(255) NOT NULL)"
        )


def _has_marker(target: Engine, key: str) -> bool:
    with target.connect() as connection:
        row = connection.execute(
            text(f"SELECT value FROM {MARKER_TABLE} WHERE key = :key"),
            {"key": key},
        ).first()
    return row is not None


def purge_all_data(target: Engine | None = None) -> None:
    """清空所有 ORM 业务表，保留 schema、Alembic 版本与维护标记表。"""
    target = target or engine
    init_db(target)
    with target.begin() as connection:
        for table in reversed(SQLModel.metadata.sorted_tables):
            connection.execute(table.delete())
        if target.dialect.name == "sqlite":
            has_sequence = connection.exec_driver_sql(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = 'sqlite_sequence'"
            ).first()
            if has_sequence is not None:
                connection.exec_driver_sql("DELETE FROM sqlite_sequence")
    if target.dialect.name == "sqlite":
        # 让删除后的页面真正回收，并清空 WAL 中可能残留的旧数据。
        with target.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("VACUUM")
            connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")


def purge_all_data_once(target: Engine | None = None) -> bool:
    """首次启动清空全部业务数据；后续启动只检查标记，不再重复删除。"""
    target = target or engine
    init_db(target)
    _ensure_marker_table(target)
    if _has_marker(target, PURGE_ALL_KEY):
        return False
    purge_all_data(target)
    _ensure_marker_table(target)
    with target.begin() as connection:
        connection.execute(
            text(
                f"INSERT INTO {MARKER_TABLE} (key, value) VALUES (:key, :value)"
            ),
            {"key": PURGE_ALL_KEY, "value": "done"},
        )
    return True
