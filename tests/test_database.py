"""T-08 验收：核心业务表能建出来，关键字段能存能读。"""

from datetime import date, datetime

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import init_db, make_engine
from app.models import (
    ALL_TABLES,
    Favorite,
    PantryItem,
    Recipe,
    RecipeRating,
    User,
)


def _memory_engine():
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def test_all_tables_exist() -> None:
    engine = _memory_engine()
    init_db(engine)
    names = set(inspect(engine).get_table_names())
    assert set(ALL_TABLES) <= names
    assert len(ALL_TABLES) == 15


def test_sqlite_engine_enables_fk_wal_and_busy_timeout(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'pragmas.db').as_posix()}")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar().lower() == "wal"
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000


def test_user_pantry_recipe_roundtrip(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    init_db(engine)

    with Session(engine) as session:
        user = User(username="龙", password_hash="hash")
        session.add(user)
        session.commit()
        session.refresh(user)

        pantry = PantryItem(user_id=user.id, name="鸡蛋", quantity=6, unit="个", expires_at=date(2026, 12, 31))
        recipe = Recipe(
            title="番茄炒蛋",
            description="家常菜",
            ingredients=[{"name": "鸡蛋", "amount": "2", "unit": "个"}],
            steps=["打蛋", "炒"],
            time_minutes=10,
            difficulty="easy",
            servings=2,
            calories_kcal=260,
            protein_g=18.5,
            carbs_g=8,
            fat_g=15,
            goal_tags=["lose_fat", "gain_muscle"],
            flavor_tags=["酸甜"],
            tasty_score=4.6,
            allergens=["egg"],
        )
        session.add(pantry)
        session.add(recipe)
        session.commit()
        session.refresh(recipe)

        assert user.taste_prefs == []
        assert user.allergens == []
        assert pantry.expires_at == date(2026, 12, 31)
        assert recipe.ingredients[0]["name"] == "鸡蛋"
        assert recipe.steps == ["打蛋", "炒"]
        assert recipe.flavor_tags == ["酸甜"]
        assert recipe.allergens == ["egg"]

        fav = Favorite(user_id=user.id, recipe_id=recipe.id)
        rating = RecipeRating(user_id=user.id, recipe_id=recipe.id, rating=5)
        session.add(fav)
        session.add(rating)
        session.commit()

    with Session(engine) as session:
        db_recipe = session.exec(select(Recipe)).one()
        assert db_recipe.title == "番茄炒蛋"
        assert db_recipe.tasty_score == 4.6
        assert session.exec(select(Favorite)).one().recipe_id == db_recipe.id
        assert session.exec(select(RecipeRating)).one().rating == 5


def test_username_unique_and_timestamps() -> None:
    engine = _memory_engine()
    init_db(engine)
    with Session(engine) as session:
        session.add(User(username="龙", password_hash="a"))
        session.commit()
        user = session.exec(select(User)).one()
        assert isinstance(user.created_at, datetime)
        assert user.created_at is not None

        session.add(User(username="龙", password_hash="b"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
