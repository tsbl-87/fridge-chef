"""多样性优先的周餐单：日期、结构、多样性与安全边界。"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Recipe, User
from app.services.fitness_plan import FitnessPlanError, resolve_plan_start
from app.services.meal_plan_artifact import build_meal_plan_artifact, meal_plan_model_summary
from app.services.tools import build_meal_plan
from data.seed import seed_recipes


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        yield session


def _user(db: Session, username: str, **fields) -> User:
    user = User(username=username, password_hash="x", **fields)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_resolve_plan_start_keywords_and_invalid() -> None:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    assert resolve_plan_start(None) == today
    assert resolve_plan_start("today") == today
    assert resolve_plan_start("tomorrow") == today + timedelta(days=1)
    assert resolve_plan_start("this_week") == monday
    assert resolve_plan_start("next_week") == monday + timedelta(days=7)
    assert resolve_plan_start("2027-01-04") == date(2027, 1, 4)
    with pytest.raises(FitnessPlanError):
        resolve_plan_start("someday")


def test_weekly_menu_is_varied_and_starts_next_week(db) -> None:
    user = _user(
        db,
        "每周菜单用户",
        sex="male",
        age=25,
        height_cm=175,
        weight_kg=70,
        activity_level="moderate",
        goal="maintain",
    )
    plan = build_meal_plan(current_user=user, session=db, scope="week", start="next_week")
    today = date.today()
    monday = today - timedelta(days=today.weekday()) + timedelta(days=7)

    assert plan["planner"] == "variety_first_v1"
    assert "reference_profile" not in plan
    assert plan["start_date"] == monday.isoformat()
    assert plan["end_date"] == (monday + timedelta(days=6)).isoformat()
    assert len(plan["days"]) == 7
    assert [day["weekday_label"] for day in plan["days"]] == [
        "周一", "周二", "周三", "周四", "周五", "周六", "周日",
    ]

    titles: list[str] = []
    for day in plan["days"]:
        slots = Counter(meal["slot"] for meal in day["meals"])
        assert slots["breakfast"] == 2
        assert slots["lunch"] == 3
        assert slots["dinner"] == 2
        assert all(meal["recipe_servings"] == 1.0 for meal in day["meals"])
        assert 1200 <= day["totals"]["calories_kcal"] <= 2600
        titles.extend(meal["title"] for meal in day["meals"])
    counts = Counter(titles)
    assert plan["unique_recipe_count"] == len(counts) >= 25
    assert max(counts.values()) <= 3
    breakfast_bases = {
        meal["title"] for day in plan["days"] for meal in day["meals"]
        if meal.get("component") == "breakfast_base"
    }
    staples = {
        meal["title"] for day in plan["days"] for meal in day["meals"]
        if meal.get("component") == "staple"
    }
    assert len(breakfast_bases) >= 5 and len(staples) >= 4
    assert any(title in {"米饭", "杂粮饭", "馒头", "杂粮馒头"} for title in staples)
    assert plan["shopping_list"]["items"]
    assert any(item["name"] for item in plan["shopping_list"]["items"])

    artifact = build_meal_plan_artifact(plan)
    assert artifact is not None and artifact["scope"] == "week"
    assert "reference_profile" not in artifact
    assert len(artifact["days"]) == 7 and len(artifact["days"][0]["meals"]) == 7
    assert artifact["days"][0]["weekday_label"] == "周一"
    assert artifact["shopping"]["count"] >= 1
    assert "recipe_servings" not in artifact["days"][0]["meals"][0]
    summary = meal_plan_model_summary(plan)
    assert summary is not None and summary["天数"] == 7
    assert "目标" in summary and "参考模式说明" not in summary
    assert "采购清单" not in summary
    first_day_meals = summary["每日"][0]["餐"]
    assert len(first_day_meals) == 3
    assert len(first_day_meals[0]["菜"]) == 2


def test_egg_allergy_is_excluded_from_weekly_menu(db) -> None:
    user = _user(
        db, "过敏月",
        sex="female", age=25, height_cm=165, weight_kg=58, activity_level="light",
        goal="maintain", allergens=["egg"],
    )
    plan = build_meal_plan(current_user=user, session=db, scope="week", start="next_week")
    assert "reference_profile" not in plan
    egg_titles = {
        recipe.title for recipe in db.exec(select(Recipe)).all()
        if "egg" in (recipe.allergens or [])
    }
    planned_titles = {
        meal["title"] for day in plan["days"] for meal in day["meals"]
    }
    assert planned_titles.isdisjoint(egg_titles)
    assert "水煮蛋" not in planned_titles and "茶叶蛋" not in planned_titles
    assert len(plan["days"]) == 7


def test_hypertension_weekly_menu_has_no_daily_danger(db) -> None:
    from app.services.medical_rules import evaluate_day_totals

    user = _user(
        db, "慢病月",
        sex="male", age=40, height_cm=172, weight_kg=78, activity_level="moderate",
        goal="maintain", chronic_tags=["hypertension"],
    )
    plan = build_meal_plan(current_user=user, session=db, scope="week", start="next_week")
    assert len(plan["days"]) == 7
    for day in plan["days"]:
        flags = evaluate_day_totals(user, day["totals"])
        assert not any(flag.get("level") == "danger" for flag in flags), user.username


def test_preferences_shape_the_week_and_are_reported(db) -> None:
    user = _user(
        db,
        "偏好月",
        sex="male",
        age=25,
        height_cm=175,
        weight_kg=70,
        activity_level="moderate",
        goal="maintain",
    )
    budget = build_meal_plan(
        current_user=user, session=db, scope="week", start="next_week",
        preferences=["budget", "quick", "light"],
    )
    assert budget["applied_preferences"] == ["budget", "light", "quick"]
    assert "已优先家常平价食材" in budget["note"]
    assert "25 分钟内" in budget["note"] and "450 kcal" in budget["note"]
    expensive_hints = (
        "三文鱼", "牛腩", "牛柳", "牛排", "牛肉", "羊肉", "肥牛", "虾", "鲈鱼",
        "排骨", "蟹", "贝", "奶酪", "黄油", "鳕鱼",
    )
    titles = [meal["title"] for day in budget["days"] for meal in day["meals"]]
    assert not any(hint in title for title in titles for hint in expensive_hints)
    for day in budget["days"]:
        for meal in day["meals"]:
            if meal.get("component") in {"lunch_main", "dinner_main"}:
                assert (meal["time_minutes"] or 99) <= 25
                assert (meal["calories_per_serving_kcal"] or 0) <= 450
    artifact = build_meal_plan_artifact(budget)
    assert artifact is not None and artifact["applied_preferences"] == ["省钱平价", "快手省时", "低卡清淡"]
    summary = meal_plan_model_summary(budget)
    assert summary is not None and summary["已应用偏好"] == ["省钱平价", "快手省时", "低卡清淡"]


def test_different_seed_gives_a_different_menu(db) -> None:
    user = _user(
        db,
        "换菜月",
        sex="male",
        age=25,
        height_cm=175,
        weight_kg=70,
        activity_level="moderate",
        goal="maintain",
    )
    first = build_meal_plan(current_user=user, session=db, scope="week", start="next_week", seed=101)
    second = build_meal_plan(current_user=user, session=db, scope="week", start="next_week", seed=202)
    first_titles = [meal["title"] for day in first["days"] for meal in day["meals"]]
    second_titles = [meal["title"] for day in second["days"] for meal in day["meals"]]
    assert first_titles != second_titles
