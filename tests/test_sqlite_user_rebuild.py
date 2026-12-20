"""旧 SQLite user 表（无 AUTOINCREMENT）启动时安全重建，防止删号后旧 JWT 错配新账号。"""

from __future__ import annotations

import sqlite3

from sqlmodel import Session, select

from app.database import init_db, make_engine
from app.models import MealLog, User


def test_old_sqlite_user_table_rebuilt_preserves_rows_and_prevents_id_reuse(tmp_path) -> None:
    path = tmp_path / "old.db"
    url = "sqlite:///" + path.as_posix()
    engine = make_engine(url)
    init_db(engine)
    with Session(engine) as session:
        for i in range(3):
            session.add(User(username=f"old{i}", password_hash="x"))
        session.commit()
        old_ids = list(session.exec(select(User.id)).all())
        session.add(MealLog(user_id=old_ids[0] or 0, dish_name="旧日志", source="manual", meal_type="lunch", calories_kcal=100, protein_g=5))
        session.commit()
    user = User(username="删号老用户", password_hash="x")
    with Session(engine) as session:
        session.add(user)
        session.commit()
        session.refresh(user)
        old_id = user.id
        session.delete(user)
        session.commit()
    engine.dispose()

    # 把表改成旧版 DDL（没有 AUTOINCREMENT）并保留现有数据/外键子表。
    raw = sqlite3.connect(path)
    ddl = raw.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='user'").fetchone()[0]
    old_ddl = ddl.replace(" PRIMARY KEY AUTOINCREMENT", " PRIMARY KEY")
    assert "AUTOINCREMENT" not in old_ddl.upper()
    cols = [r[1] for r in raw.execute("PRAGMA table_info(user)").fetchall()]
    rows = raw.execute("SELECT * FROM user ORDER BY id").fetchall()
    raw.execute("PRAGMA foreign_keys=OFF")
    raw.execute("DROP TABLE user")
    raw.execute(old_ddl)
    raw.execute("CREATE UNIQUE INDEX ix_user_username ON user(username)")
    placeholders = ",".join("?" for _ in cols)
    raw.executemany(
        f"INSERT INTO user({','.join(cols)}) VALUES ({placeholders})", rows
    )
    raw.commit()
    raw.close()

    engine = make_engine(url)
    try:
        init_db(engine)
        raw = sqlite3.connect(path)
        rebuilt = raw.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='user'").fetchone()[0]
        assert "AUTOINCREMENT" in rebuilt.upper()
        assert [r[0] for r in raw.execute("SELECT id FROM user ORDER BY id").fetchall()] == old_ids
        seq = raw.execute("SELECT seq FROM sqlite_sequence WHERE name='user'").fetchone()[0]
        assert seq >= 10_000_000
        raw.close()
        with Session(engine) as session:
            # 旧删号用户和旧日志仍在（外键未破坏）；新注册 id 高于所有旧 id，不能接管旧 token 主体。
            assert session.exec(select(User).where(User.id == old_id)).first() is None
            assert session.exec(select(MealLog).where(MealLog.user_id == old_ids[0])).first() is not None
            new_user = User(username="新用户", password_hash="x")
            session.add(new_user)
            session.commit()
            session.refresh(new_user)
            assert (new_user.id or 0) > 10_000_000 and new_user.id != old_id
    finally:
        engine.dispose()
