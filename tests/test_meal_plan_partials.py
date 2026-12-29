"""交接遗留餐单回归：5 个 partial 画像修复、周计划多样性、慢病宏量/上限一致。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app.database import init_db
from app.models import User
from app.services.fitness_plan import (
    _macro_tolerances_ok,
    build_fitness_meal_plan,
    build_weekly_meal_plan,
)
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes


@pytest.fixture()
def db() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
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


def _assert_macro_tolerances(plan: dict) -> None:
    totals = {key: plan["totals"][key] for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g")}
    targets = {
        "calories_kcal": plan["targets"]["daily_calories_kcal"],
        "protein_g": plan["targets"]["protein_g"],
        "carbs_g": plan["targets"]["carbs_g"],
        "fat_g": plan["targets"]["fat_g"],
    }
    assert _macro_tolerances_ok(totals, targets)


@pytest.mark.parametrize(
    ("profile", "overrides", "chronic", "expected_target"),
    [
        ("male25_fit", {
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle",
            "fitness_goals": ["gain_muscle"],
        }, "type2_diabetes", {"protein_g": (123, 130), "fat_g": (86, 91)}),
        ("female25_lose", {}, "type2_diabetes", {"protein_g": (110, 117), "fat_g": (77, 82)}),
        ("female25_lose", {}, "hyperlipidemia", {"protein_g": (110, 117), "fat_g": (53, 53)}),
    ],
)
def test_former_partial_profiles_now_meet_macro_targets(
    db, profile: str, overrides: dict, chronic: str, expected_target: dict
) -> None:
    user = _user(db, f"partial_{profile}_{chronic}", chronic_tags=[chronic], **overrides)
    rest = build_fitness_meal_plan(db, user, scope="day", day_type="rest")
    training = build_fitness_meal_plan(db, user, scope="day", day_type="training")
    for index, plan in enumerate((rest, training)):
        assert plan["plan_checks"]["target_achieved"] is True
        assert plan["plan_checks"]["partial"] is False
        assert plan["targets"]["protein_g"] == expected_target["protein_g"][index]
        assert plan["targets"]["fat_g"] == expected_target["fat_g"][index]
        _assert_macro_tolerances(plan)
        if chronic == "type2_diabetes":
            # 糖尿病合并健身：蛋白质 19% / 脂肪 30% / 其余碳水（维持期热量基线不变）。
            kcal = plan["targets"]["daily_calories_kcal"]
            assert abs(plan["targets"]["protein_g"] * 4 / kcal - 0.19) < 0.01
            assert abs(plan["targets"]["fat_g"] * 9 / kcal - 0.30) < 0.02
            assert plan["plan_checks"]["meal_gl_guardrail_40"] is True
        else:
            # 高脂血症：脂肪目标不得高于每日上限（以前目标 64 g > 上限 53 g，数学上不可能达标）。
            assert plan["targets"]["fat_g"] <= 53
            assert plan["totals"]["fat_g"] <= 53
        assert not [w for w in plan["health_warnings"] if w.get("level") == "danger"]


def test_diabetes_fitness_maintain_baseline_is_kept_and_target_note_present(db) -> None:
    user = _user(
        db, "partial_baseline_note", sex="male", age=25, height_cm=175, weight_kg=70,
        activity_level="moderate", goal="gain_muscle", fitness_goals=["gain_muscle"],
        chronic_tags=["type2_diabetes"], training_days_per_week=4,
    )
    plan = build_fitness_meal_plan(db, user, scope="day", day_type="rest")
    assert plan["target_adjusted"] is True
    assert "维持期安全基线" in plan["target_note"]
    assert plan["targets"]["daily_calories_kcal"] == 2594  # 不套用增肌盈余


def test_hypertension_fitness_training_day_fallback_is_still_transparent(db) -> None:
    user = _user(
        db, "partial_htn_fallback", sex="male", age=25, height_cm=175, weight_kg=70,
        activity_level="moderate", goal="gain_muscle", fitness_goals=["gain_muscle"],
        chronic_tags=["hypertension"], training_days_per_week=4,
    )
    rest = build_fitness_meal_plan(db, user, scope="day", day_type="rest")
    assert rest["plan_checks"]["target_achieved"] is True
    assert rest["plan_checks"]["partial"] is False
    training = build_fitness_meal_plan(db, user, scope="day", day_type="training")
    assert training["requested_day_type"] == "training"
    assert "training_day_fallback" in {w["code"] for w in training["health_warnings"]}
    assert training["plan_checks"]["partial"] is True
    assert training["totals"]["sodium_mg"] <= 2000


def test_weekly_plans_are_seven_distinct_achieved_days_across_chronic_states(
    db, generous_week_scan_budget
) -> None:
    for name, tags in (
        ("none", []), ("diabetes", ["type2_diabetes"]), ("hypertension", ["hypertension"]),
        ("hyperlipidemia", ["hyperlipidemia"]), ("gout", ["gout"]),
    ):
        user = _user(
            db, f"partial_week_{name}", sex="male", age=30, height_cm=175, weight_kg=70,
            activity_level="moderate", goal="maintain", profile_direction="medical" if tags else "healthy",
            fitness_goals=[], chronic_tags=tags, training_days_per_week=4,
        )
        week = build_weekly_meal_plan(db, user)
        signatures = {tuple(meal["recipe_id"] for meal in day["meals"]) for day in week["days"]}
        assert len(week["days"]) == 7
        assert len(signatures) == 7 and week["variety_limited"] is False
        assert all(day["plan_checks"]["target_achieved"] and not day["plan_checks"]["partial"] for day in week["days"])
