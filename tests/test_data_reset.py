"""一次性清空：删除所有业务数据，同时保证后续重启不重复清空。"""

from sqlalchemy import text
from sqlmodel import Session, select

from app.database import init_db, make_engine
from app.models import Favorite, FoodNutrition, Recipe, User
from app.services.data_reset import PURGE_ALL_KEY, purge_all_data_once


def _seed(engine) -> None:
    init_db(engine)
    with Session(engine) as session:
        user = User(username="待清理账号", password_hash="hash")
        session.add(user)
        session.flush()
        builtin = Recipe(title="默认菜", owner_id=None, source="builtin")
        custom = Recipe(title="我的菜", owner_id=user.id, is_custom=True, source="ai")
        session.add(builtin)
        session.add(custom)
        session.flush()
        session.add(Favorite(user_id=user.id, recipe_id=builtin.id))
        session.add(FoodNutrition(food_name="默认食物"))
        session.commit()


def test_first_run_purges_everything_and_marker_prevents_later_wipes(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'purge.db').as_posix()}")
    _seed(engine)
    assert purge_all_data_once(engine) is True

    with engine.connect() as connection:
        for table in ("user", "recipe", "favorite", "food_nutrition"):
            assert connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one() == 0
        row = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert row
        marker = connection.execute(
            text("SELECT value FROM maintenance_marker WHERE key = :key"),
            {"key": PURGE_ALL_KEY},
        ).scalar_one()
        assert marker == "done"

    with Session(engine) as session:
        session.add(User(username="清理后新账号", password_hash="hash"))
        session.commit()

    assert purge_all_data_once(engine) is False
    with Session(engine) as session:
        assert [user.username for user in session.exec(select(User)).all()] == ["清理后新账号"]
        assert session.exec(select(Recipe)).all() == []
        assert session.exec(select(FoodNutrition)).all() == []
    engine.dispose()
