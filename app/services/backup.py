"""SQLite 一致性备份 / 恢复演练辅助（T-144）。

- backup_sqlite(engine, dest)：用 sqlite3 的在线 backup API（WAL 下也能拿到一致快照），
  先写 .tmp 再原子替换目标文件，返回大小与 integrity_check 结果。
- restore_sqlite(backup_path, target_path)：把备份文件复制成新的数据库文件（演练/恢复用）。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine


def sqlite_path(engine: Engine) -> Path:
    if engine.dialect.name != "sqlite":
        raise ValueError("backup_sqlite 仅支持 SQLite 文件库")
    database = engine.url.database
    if not database or database == ":memory:":
        raise ValueError("内存 SQLite 不能做文件备份")
    return Path(database)


def sqlite_integrity(path: str | Path) -> str:
    connection = sqlite3.connect(str(path), timeout=30)
    try:
        row = connection.execute("PRAGMA integrity_check").fetchone()
        return str(row[0]) if row else "unknown"
    finally:
        connection.close()


def backup_sqlite(engine: Engine, destination: str | Path) -> dict[str, Any]:
    """在线备份；成功后返回 {source, destination, bytes, integrity}。"""
    source_path = sqlite_path(engine)
    destination_path = Path(destination)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = destination_path.with_name(destination_path.name + ".tmp")
    if temp_path.exists():
        temp_path.unlink()
    source = sqlite3.connect(str(source_path), timeout=30)
    target = sqlite3.connect(str(temp_path), timeout=30)
    try:
        source.backup(target)
        integrity = str(target.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        target.close()
        source.close()
    os.replace(temp_path, destination_path)
    return {
        "source": str(source_path),
        "destination": str(destination_path),
        "bytes": destination_path.stat().st_size,
        "integrity": integrity,
    }


def restore_sqlite(backup_path: str | Path, target_path: str | Path) -> Path:
    """把备份复制成目标库（不覆盖已有目标）。"""
    target = Path(target_path)
    if target.exists():
        raise FileExistsError(f"恢复目标已存在：{target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(backup_path, target)
    return target
