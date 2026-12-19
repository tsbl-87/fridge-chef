r"""T-144 SQLite 备份恢复演练：在线备份 → 删除源库模拟丢失 → 从备份恢复 → 登录/读数据验证。

用法：.\.venv\Scripts\python.exe scripts\backup_restore_check.py
输出：evaluation/results/backup-restore-check.json
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WORKDIR = Path(tempfile.mkdtemp(prefix="fridgechef-backup-"))
SOURCE_PATH = WORKDIR / "live.db"
# 在导入 app.config 之前指向我们的临时源库（TestClient lifespan 也会用它）。
os.environ["DATABASE_URL"] = "sqlite:///" + SOURCE_PATH.as_posix()
os.environ.setdefault("JWT_SECRET", "backup-restore-check-jwt-secret-0123456789abcdef")
os.environ.setdefault("AUTH_COOKIE_ENABLED", "0")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app.database import (  # noqa: E402
    ALEMBIC_HEAD_REVISION,
    get_session,
    init_db,
    make_engine,
)
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.services.backup import backup_sqlite, restore_sqlite, sqlite_integrity  # noqa: E402
from data.seed import seed_recipes  # noqa: E402

USERNAME = "备份演练用户"
PASSWORD = "secret123"


def _counts(path: Path) -> dict[str, int]:
    connection = sqlite3.connect(str(path))
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        return {
            name: connection.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            for name in sorted(names)
        }
    finally:
        connection.close()


def main() -> int:
    init_db()  # 默认 engine 已按环境变量指向 SOURCE_PATH
    from app.database import engine as source_engine

    with Session(source_engine) as session:
        seed_recipes(session)
        session.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        session.commit()

    source_counts = _counts(SOURCE_PATH)
    backup_path = WORKDIR / "backup.db"
    backup_info = backup_sqlite(source_engine, backup_path)
    backup_counts = _counts(backup_path)
    integrity = sqlite_integrity(backup_path)

    # 模拟灾难：把源库、WAL、SHM 都删掉（只剩备份）。
    source_engine.dispose()
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(SOURCE_PATH) + suffix)
        if target.exists():
            target.unlink()
    assert not SOURCE_PATH.exists()

    restored_path = WORKDIR / "restored.db"
    restore_sqlite(backup_path, restored_path)
    restored_engine = make_engine("sqlite:///" + restored_path.as_posix())
    restored_counts = _counts(restored_path)

    def override_get_session():
        with Session(restored_engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    login_status = 0
    me_status = 0
    me_username = ""
    try:
        with TestClient(app) as client:
            login = client.post(
                "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
            )
            login_status = login.status_code
            if login.status_code == 200:
                token = login.json()["access_token"]
                me = client.get(
                    "/api/auth/me", headers={"Authorization": "Bearer " + token}
                )
                me_status = me.status_code
                me_username = me.json().get("username", "")
    finally:
        app.dependency_overrides.clear()
        restored_engine.dispose()

    with sqlite3.connect(str(restored_path)) as connection:
        version = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()[0]

    checks = {
        "backup_integrity_ok": backup_info["integrity"] == "ok",
        "backup_counts_equal_source": backup_counts == source_counts,
        "restored_counts_equal_source": restored_counts == source_counts,
        "restored_integrity_ok": integrity == "ok",
        "restored_alembic_head": version == ALEMBIC_HEAD_REVISION,
        "login_after_restore": login_status == 200 and me_status == 200,
        "me_username_matches": me_username == USERNAME,
    }
    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source_counts": source_counts,
        "backup": backup_info,
        "restored_counts": restored_counts,
        "alembic_version": version,
        "login_status": login_status,
        "me_status": me_status,
        "checks": checks,
        "passed": all(checks.values()),
        "notes": "source DB deleted before restore (simulated loss); login against restored DB via TestClient + dependency override",
    }
    out = ROOT / "evaluation" / "results" / "backup-restore-check.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    try:
        shutil.rmtree(WORKDIR, ignore_errors=True)
    except OSError:
        pass
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
