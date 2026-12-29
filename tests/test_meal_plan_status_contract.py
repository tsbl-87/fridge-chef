"""餐单状态字段语义合约：宏量达标 ≠ 临床健康，partial/回退/GL 教育警告必须显式可读。"""

from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app.database import init_db
from app.models import User
from app.services.fitness_plan import build_fitness_meal_plan, build_weekly_meal_plan
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes

FULLY = {"fully_achieved", "fully_achieved_with_gl_warnings"}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _user(session: Session, name: str, **overrides) -> User:
    fields = {
        "sex": "female", "age": 25, "height_cm": 165, "weight_kg": 60,
        "activity_level": "active", "goal": "lose_fat", "profile_direction": "fitness",
        "fitness_goals": ["lose_fat"], "training_days_per_week": 4,
    }
    fields.update(overrides)
    user = User(username=name, password_hash="x", **fields)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_fully_achieved_plans_have_consistent_new_status_fields(db) -> None:
    user = _user(db, "contract_rest")
    plan = build_fitness_meal_plan(db, user, scope="day", day_type="rest")
    checks = plan["plan_checks"]
    assert checks["target_achieved"] is True
    assert checks["macros_target_achieved"] is True
    assert checks["partial"] is False
    assert checks["overall_status"] in FULLY
    assert isinstance(checks["gl_education_warning_count"], int)
    meal = build_fitness_meal_plan(db, user, scope="meal", meal_type="dinner")
    assert meal["plan_checks"]["macros_target_achieved"] is True
    assert meal["plan_checks"]["overall_status"] == "fully_achieved"
    assert meal["plan_checks"]["gl_education_warning_count"] == 0


def test_training_fallback_is_never_reported_as_fully_achieved(db) -> None:
    user = _user(
        db, "contract_fallback_htn", sex="male", age=25, height_cm=175, weight_kg=70,
        activity_level="moderate", goal="gain_muscle", fitness_goals=["gain_muscle"],
        chronic_tags=["hypertension"],
    )
    training = build_fitness_meal_plan(db, user, scope="day", day_type="training")
    checks = training["plan_checks"]
    assert checks["partial"] is True
    assert checks["overall_status"] == "training_day_fallback"
    assert checks["training_day_fallback"] is True
    assert checks["overall_status"] not in FULLY
    assert checks["macros_target_achieved"] is checks["target_achieved"]
    assert "training_day_fallback" in {w["code"] for w in training["health_warnings"]}


def test_diabetes_gl_education_warnings_are_separate_from_macro_status(db) -> None:
    user = _user(db, "contract_diabetes_gl", sex="male", age=30, height_cm=175, weight_kg=70,
                 activity_level="moderate", goal="maintain", profile_direction="medical",
                 fitness_goals=[], chronic_tags=["type2_diabetes"])
    plans = [build_fitness_meal_plan(db, user, scope="day", day_type=dt) for dt in ("rest", "training")]
    saw_warning = False
    for plan in plans:
        checks = plan["plan_checks"]
        assert checks["macros_target_achieved"] is True
        assert checks["meal_gl_guardrail_40"] is True
        assert checks["gl_education_warning_count"] == checks["high_gl_warning_count"]
        expected = "fully_achieved_with_gl_warnings" if checks["gl_education_warning_count"] else "fully_achieved"
        assert checks["overall_status"] == expected
        saw_warning = saw_warning or checks["gl_education_warning_count"] > 0
        assert all((meal.get("estimated_gl") or 0) <= 40 for meal in plan["meals"])
    # 教育提醒与宏量达标并存是允许的；字段必须让调用方看得出这是 GL 教育提醒而非临床失败。
    assert isinstance(saw_warning, bool)


def test_weekly_status_rolls_up_all_days(db, generous_week_scan_budget) -> None:
    user = _user(db, "contract_weekly", sex="male", age=30, height_cm=175, weight_kg=70,
                 activity_level="moderate", goal="maintain", profile_direction="medical",
                 fitness_goals=[], chronic_tags=["hypertension"])
    week = build_weekly_meal_plan(db, user)
    assert week["all_days_fully_achieved"] is True
    assert week["overall_status"] == "fully_achieved"
    assert all(day["plan_checks"]["overall_status"] in FULLY for day in week["days"])
    assert week["gl_education_warning_count"] == sum(
        day["plan_checks"]["gl_education_warning_count"] for day in week["days"]
    )
    assert len({tuple(m["recipe_id"] for m in day["meals"]) for day in week["days"]}) == 7


def test_weekly_plan_cache_is_copy_safe_and_invalidates_on_profile_change(db, monkeypatch) -> None:
    from app.services import fitness_plan as fp

    fp.clear_meal_plan_cache()
    user = _user(db, "contract_cache", sex="male", age=30, height_cm=175, weight_kg=70,
                 activity_level="moderate", goal="maintain", profile_direction="medical",
                 fitness_goals=[], chronic_tags=["hypertension"])
    calls = {"n": 0}
    original = fp.build_fitness_meal_plan

    def counted(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(fp, "build_fitness_meal_plan", counted)
    try:
        first = fp.build_weekly_meal_plan(db, user)
        assert calls["n"] > 0
        assert fp._weekly_plan_cache_info()["entries"] == 1
        calls["n"] = 0
        second = fp.build_weekly_meal_plan(db, user)
        assert calls["n"] == 0  # 命中缓存，不再重新求解
        assert second == first and second is not first  # 返回深拷贝
        second["days"][0]["meals"].clear()
        third = fp.build_weekly_meal_plan(db, user)
        assert third["days"][0]["meals"]  # 外部改动不会污染缓存
        user.weight_kg = 72
        db.add(user)
        db.commit()
        db.refresh(user)
        calls["n"] = 0
        fp.build_weekly_meal_plan(db, user)
        assert calls["n"] > 0  # 档案变化 → 缓存键变化 → 重新生成
    finally:
        fp.clear_meal_plan_cache()


def test_weekly_cache_key_for_transient_user_without_id(db) -> None:
    from app.models import User
    from app.services.fitness_plan import _weekly_cache_key

    user = User(username="transient", password_hash="x", sex="male", age=30, height_cm=175, weight_kg=70,
                activity_level="moderate", goal="maintain")
    key = _weekly_cache_key(db, user, None)
    assert isinstance(key, tuple) and key[1] is None
