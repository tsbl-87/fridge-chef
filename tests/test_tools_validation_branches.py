"""tools.py 参数校验/早返回分支的表驱动测试（内存库，不联网）。"""

from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import User
from app.services import tools
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)
        user = User(username="tools_validation", password_hash="x", goal="", sex="male", age=30,
                    height_cm=175, weight_kg=70, activity_level="moderate")
        session.add(user)
        session.commit()
        session.refresh(user)
        yield session, user
    engine.dispose()


def test_add_shopping_items_validation_branches(db) -> None:
    session, user = db
    for items in ([], "not-list", ["not-dict"], [{}], [{"name": "   "}], [{"name": "x"}] * 51):
        with pytest.raises(tools.ToolError):
            tools.add_shopping_items(current_user=user, session=session, items=items)
    ok = tools.add_shopping_items(current_user=user, session=session, items=[{"name": "鸡蛋", "quantity": 2, "unit": "个"}])
    assert ok["count"] == 1


def test_add_pantry_items_and_remove_branches(db) -> None:
    session, user = db
    for items in ([], "not-list", [{}]):
        with pytest.raises(tools.ToolError):
            tools.add_pantry_items(current_user=user, session=session, items=items)
    with pytest.raises(tools.ToolError):
        tools.remove_pantry_item(current_user=user, session=session, name="  ")
    with pytest.raises(tools.ToolError):
        tools.remove_pantry_item(current_user=user, session=session, name="不存在的食材")


def test_recommend_exercises_and_daily_advice_validation_branches(db) -> None:
    session, user = db
    for kwargs in ({}, {"goal": "bad"}, {"goal": "maintain", "level": "bad"}, {"goal": "maintain", "max_time_minutes": 1}):
        with pytest.raises(tools.ToolError):
            tools.recommend_exercises(current_user=user, session=session, **kwargs)
    for kwargs in ({}, {"goal": "bad"}, {"goal": "maintain", "level": "bad"}, {"goal": "maintain", "date": "2026-13-99"}):
        with pytest.raises(tools.ToolError):
            tools.get_daily_fitness_advice(current_user=user, session=session, **kwargs)
    advice = tools.get_daily_fitness_advice(current_user=user, session=session, goal="maintain", date="2026-12-22")
    assert isinstance(advice, dict)


def test_reminder_weight_and_mode_validation_branches(db) -> None:
    session, user = db
    with pytest.raises(tools.ToolError):
        tools.create_reminder(current_user=user, session=session, text="  ", remind_at="2026-12-22T09:00:00+08:00")
    with pytest.raises(tools.ToolError):
        tools.create_reminder(current_user=user, session=session, text="提醒", remind_at="not-a-date")
    ok = tools.create_reminder(current_user=user, session=session, text="提醒", remind_at="2026-12-22T09:00:00")
    assert ok["id"]
    with pytest.raises(tools.ToolError):
        tools.create_reminder(current_user=user, session=session, text="提醒", remind_at="2026-12-22T09:00:00+08:00", ingredient_id=999999)
    for bad in ("abc", 10, 400):
        with pytest.raises(tools.ToolError):
            tools.log_weight(current_user=user, session=session, weight_kg=bad)
    with pytest.raises(tools.ToolError):
        tools.set_health_mode(current_user=user, session=session, mode="bad")
    medical = tools.set_health_mode(current_user=user, session=session, mode="medical")
    assert "医疗健康" in medical["message"]


def test_recommend_recipes_without_pantry_raises(db) -> None:
    session, user = db
    with pytest.raises(tools.ToolError):
        tools.recommend_recipes(current_user=user, session=session)
