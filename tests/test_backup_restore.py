"""T-144 SQLite 一致性备份：在线 backup API 保留 WAL 已提交数据，integrity_check 为 ok，恢复到新库可读。"""

from __future__ import annotations

import sqlite3

import pytest
from sqlmodel import Session, select

from app.database import init_db, make_engine
from app.models import Recipe, User
from app.security import hash_password
from app.services.backup import backup_sqlite, restore_sqlite, sqlite_integrity, sqlite_path
from data.seed import seed_recipes


def _counts(path) -> dict[str, int]:
    connection = sqlite3.connect(str(path))
    try:
        return {
            table: connection.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
            for table in ("user", "recipe", "refresh_token", "audit_event", "alembic_version")
        }
    finally:
        connection.close()


def test_backup_sqlite_keeps_wal_committed_data_and_integrity(tmp_path) -> None:
    source_path = tmp_path / "live.db"
    engine = make_engine(f"sqlite:///{source_path.as_posix()}")
    init_db(engine)
    with Session(engine) as session:
        seed_recipes(session)
        session.add(
            User(username="备份演练用户", password_hash=hash_password("secret123"))
        )
        session.commit()
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar().lower() == "wal"

    destination = tmp_path / "backup.db"
    info = backup_sqlite(engine, destination)
    assert info["integrity"] == "ok"
    assert info["bytes"] > 0
    assert info["destination"] == str(destination)
    assert sqlite_integrity(destination) == "ok"
    assert sqlite_path(engine) == source_path

    source_counts = _counts(source_path)
    backup_counts = _counts(destination)
    assert backup_counts == source_counts
    assert backup_counts["user"] == 1 and backup_counts["recipe"] > 0
    assert backup_counts["audit_event"] == 0 and backup_counts["alembic_version"] == 1

    # 恢复：复制到新路径并直接读回（无需跑迁移）。
    restored_path = tmp_path / "restored.db"
    restore_sqlite(destination, restored_path)
    restored_engine = make_engine(f"sqlite:///{restored_path.as_posix()}")
    with Session(restored_engine) as session:
        assert session.exec(select(User)).one().username == "备份演练用户"
        assert len(list(session.exec(select(Recipe)).all())) == source_counts["recipe"]
    assert _counts(restored_path) == source_counts

    # init_db 对恢复库幂等（alembic head 不重写表数据）。
    from app.database import ALEMBIC_HEAD_REVISION

    init_db(restored_engine)
    with restored_engine.connect() as connection:
        assert (
            connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
            == ALEMBIC_HEAD_REVISION
        )
    assert _counts(restored_path) == source_counts
    restored_engine.dispose()
    engine.dispose()


def test_restore_refuses_to_overwrite_existing_target(tmp_path) -> None:
    backup = tmp_path / "b.db"
    backup.write_bytes(b"x")
    target = tmp_path / "exists.db"
    target.write_bytes(b"y")
    with pytest.raises(FileExistsError):
        restore_sqlite(backup, target)
    assert target.read_bytes() == b"y"


def test_backup_only_supports_file_sqlite(tmp_path) -> None:
    memory_engine = make_engine("sqlite://")
    with pytest.raises(ValueError):
        backup_sqlite(memory_engine, tmp_path / "x.db")
    assert not (tmp_path / "x.db").exists()
