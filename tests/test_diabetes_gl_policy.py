"""糖尿病 GL 策略回归：GL ≥ 20 为教育性提醒；糖尿病餐单每餐估算 GL ≤ 40 为规划护栏。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app.database import init_db
from app.models import User
from app.services.fitness_plan import (
    _diabetes_gl_within_guardrail,
    _max_portion_for_diabetes_gl,
    build_fitness_meal_plan,
    build_weekly_meal_plan,
)
from app.services.food_nutrition import seed_food_nutrition
from app.services.medical_rules import (
    DIABETES_MEAL_GL_PLAN_MAX,
    DIABETES_MEAL_GL_WARN,
    estimate_meal_gl,
    evaluate_meal,
)
from data.seed import seed_recipes

ROOT = Path(__file__).resolve().parents[1]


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


def _diabetic(session: Session, name: str, **overrides) -> User:
    fields = {
        "sex": "female", "age": 35, "height_cm": 160, "weight_kg": 55,
        "activity_level": "light", "goal": "maintain", "profile_direction": "healthy",
        "fitness_goals": [], "chronic_tags": ["type2_diabetes"],
    }
    fields.update(overrides)
    user = User(username=name, password_hash="x", **fields)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assert_diabetes_meal_policy(meal: dict) -> None:
    codes = {flag["code"] for flag in meal.get("chronic_flags") or []}
    assert all(flag["level"] == "warning" for flag in meal.get("chronic_flags") or [])
    gl = meal["estimated_gl"]
    if meal["estimated_gi"] is None:
        # 未知 GI 不冒充低 GL：按最坏情形 GI=100 折算，本餐碳水须不超过规划护栏 40 g。
        assert gl is None
        assert meal["carbs_g"] <= DIABETES_MEAL_GL_PLAN_MAX
        assert "high_gl" not in codes
    else:
        assert gl is not None and gl <= DIABETES_MEAL_GL_PLAN_MAX
        assert gl == estimate_meal_gl(meal["carbs_g"], meal["estimated_gi"])
        # 同一阈值：估算 GL ≥ 20 必须带教育提醒，< 20 不应带 high_gl。
        assert ("high_gl" in codes) == (gl >= DIABETES_MEAL_GL_WARN)


def _assert_diabetes_plan_policy(plan: dict) -> None:
    checks = plan["plan_checks"]
    assert checks["meal_gl_guardrail_40"] is True
    flagged = [
        meal for meal in plan["meals"]
        if any(flag["code"] == "high_gl" for flag in meal.get("chronic_flags") or [])
    ]
    assert checks["high_gl_warning_count"] == len(flagged)
    for meal in plan["meals"]:
        _assert_diabetes_meal_policy(meal)


def test_gl_constants_separate_education_threshold_from_plan_guardrail() -> None:
    assert DIABETES_MEAL_GL_WARN == 20.0
    assert DIABETES_MEAL_GL_PLAN_MAX == 40.0
    assert DIABETES_MEAL_GL_WARN < DIABETES_MEAL_GL_PLAN_MAX


def test_estimate_meal_gl_rounds_and_handles_missing_values() -> None:
    assert estimate_meal_gl(40.0, 50) == 20.0
    assert estimate_meal_gl(39.8, 50) == 19.9
    assert estimate_meal_gl(-5, 50) == 0.0
    assert estimate_meal_gl(None, 50) is None
    assert estimate_meal_gl(40.0, None) is None


def test_evaluate_meal_high_gl_is_educational_warning_at_20() -> None:
    user = User(username="gl-boundary", password_hash="x", chronic_tags=["type2_diabetes"])
    metrics = {"carbs_g": 40.0, "gi_value": 50, "added_sugar_g": 0, "sodium_mg": 0, "fat_g": 0}

    def flags_of(meal: dict, totals: dict | None = None) -> list[dict]:
        return evaluate_meal(user, meal, totals if totals is not None else meal)

    # 40 g 碳水 × GI 50 / 100 = GL 20.0，达到教育提醒阈值 20。
    boundary = flags_of(metrics)
    high_gl = next(flag for flag in boundary if flag["code"] == "high_gl")
    assert high_gl["level"] == "warning"
    assert high_gl["tag"] == "type2_diabetes"
    assert "教育性提醒" in high_gl["message"] and "不是临床上限" in high_gl["message"]
    assert "high_gl" not in {flag["code"] for flag in flags_of({**metrics, "carbs_g": 39.8})}
    assert "high_gl" not in {flag["code"] for flag in flags_of({"gi_value": 50, "added_sugar_g": 0})}
    assert "high_gl" in {
        flag["code"] for flag in flags_of({"gi_value": 50, "added_sugar_g": 0}, {"carbs_g": 40.0})
    }
    no_diabetes = User(username="gl-none", password_hash="x", chronic_tags=[])
    assert evaluate_meal(no_diabetes, metrics, metrics) == []


def test_diabetes_gl_guardrail_helpers_cap_portions_at_40() -> None:
    # 酸奶水果杯：每份 42 g 碳水 × GI 41 → 一份 GL 17.2；单餐规划护栏 40 对应最大 2.32 份。
    meta = {"carbs_g": 42.0, "gi_value": 41, "gl_per_serving": 17.2}
    cap = _max_portion_for_diabetes_gl(meta)
    assert cap == 2.32
    assert _diabetes_gl_within_guardrail(meta, cap)
    assert not _diabetes_gl_within_guardrail(meta, 2.33)

    # 护栏含等号：80 g 碳水 × GI 50 = GL 40.0 放行，40.4 不放行。
    edge = {"carbs_g": 80.0, "gi_value": 50, "gl_per_serving": 40.0}
    assert _diabetes_gl_within_guardrail(edge, 1.0)
    assert not _diabetes_gl_within_guardrail(edge, 1.01)

    # 0.5 份也超过护栏的菜、已知 GI 但缺 GL 的异常数据，都不进入糖尿病单餐候选。
    assert _max_portion_for_diabetes_gl({"carbs_g": 120.0, "gi_value": 80, "gl_per_serving": 96.0}) is None
    assert _max_portion_for_diabetes_gl({"carbs_g": 10.0, "gi_value": 50, "gl_per_serving": None}) is None
    assert _max_portion_for_diabetes_gl({"carbs_g": 0.0, "gi_value": None, "gl_per_serving": None}) == 3.0

    # 未知 GI：按最坏情形 GI=100 兜底，用“本餐碳水 ≤ 40 g”代替 GL 护栏。
    unknown = {"carbs_g": 18.0, "gi_value": None, "gl_per_serving": None}
    assert _diabetes_gl_within_guardrail(unknown, 1.0)
    unknown_cap = _max_portion_for_diabetes_gl(unknown)
    assert unknown_cap == 2.22
    assert _diabetes_gl_within_guardrail(unknown, unknown_cap)
    assert not _diabetes_gl_within_guardrail(unknown, 2.23)


def test_diabetes_day_plans_keep_gl_guardrail_and_explain_warnings(db) -> None:
    profiles = [
        ("male25_fit", {
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle", "profile_direction": "fitness",
            "fitness_goals": ["gain_muscle"],
        }),
        ("female35_sed", {
            "sex": "female", "age": 35, "height_cm": 160, "weight_kg": 55,
            "activity_level": "light", "goal": "maintain",
        }),
        ("male60_med", {
            "sex": "male", "age": 60, "height_cm": 170, "weight_kg": 65,
            "activity_level": "sedentary", "goal": "maintain", "profile_direction": "medical",
        }),
        ("female25_lose", {
            "sex": "female", "age": 25, "height_cm": 165, "weight_kg": 60,
            "activity_level": "active", "goal": "lose_fat", "profile_direction": "fitness",
            "fitness_goals": ["lose_fat"],
        }),
    ]
    achieved_profiles = {"female35_sed", "male60_med"}
    for name, overrides in profiles:
        user = _diabetic(db, f"gl_{name}", **overrides)
        for day_type in ("rest", "training"):
            plan = build_fitness_meal_plan(db, user, scope="day", day_type=day_type)
            assert plan["meals"]
            _assert_diabetes_plan_policy(plan)
            # 教育提醒不否决餐单：这 4 个画像的达标/partial 结果与策略调整前一致。
            assert plan["plan_checks"]["target_achieved"] == (name in achieved_profiles)


def test_default_diabetic_profile_keeps_macro_target_with_educational_gl_warnings(db) -> None:
    user = _diabetic(
        db, "gl_default", sex="male", age=30, height_cm=175, weight_kg=70,
        activity_level="moderate", goal="maintain", profile_direction="medical",
    )
    rest = build_fitness_meal_plan(db, user, scope="day", day_type="rest")
    assert rest["plan_checks"]["target_achieved"] is True
    assert rest["plan_checks"]["partial"] is False
    _assert_diabetes_plan_policy(rest)
    assert rest["plan_checks"]["high_gl_warning_count"] >= 1
    flagged = [
        meal for meal in rest["meals"]
        if any(flag["code"] == "high_gl" for flag in meal["chronic_flags"])
    ]
    assert flagged and all(meal["estimated_gl"] >= DIABETES_MEAL_GL_WARN for meal in flagged)


def test_diabetes_single_meal_scope_respects_gl_guardrail(db) -> None:
    user = _diabetic(db, "gl_single")
    for meal_type in ("breakfast", "lunch", "dinner", "snack", "pre_workout", "post_workout", "regular"):
        plan = build_fitness_meal_plan(db, user, scope="meal", meal_type=meal_type)
        assert len(plan["meals"]) == 1
        _assert_diabetes_plan_policy(plan)


def test_diabetes_weekly_plan_has_gl_guardrail_and_stays_diverse(db) -> None:
    user = _diabetic(
        db, "gl_week", sex="male", age=30, height_cm=175, weight_kg=70,
        activity_level="moderate", goal="maintain", profile_direction="medical",
    )
    week = build_weekly_meal_plan(db, user)
    assert len(week["days"]) == 7
    assert week["variety_limited"] is False
    for day in week["days"]:
        _assert_diabetes_plan_policy(day)


def test_meal_plan_ui_surfaces_gl_policy_and_plan_warnings() -> None:
    js = (ROOT / "app" / "static" / "sdd-progress.js").read_text(encoding="utf-8")
    i18n = (ROOT / "app" / "static" / "i18n.js").read_text(encoding="utf-8")
    css = (ROOT / "app" / "static" / "sdd.css").read_text(encoding="utf-8")
    for token in ("planGlRuleNote", "planWarnings", "meal_gl_guardrail_40", "health_warnings"):
        assert token in js
    assert "糖尿病餐单：每餐估算 GL 控制在 40 以内" in js
    assert "糖尿病餐单：每餐估算 GL 控制在 40 以内" in i18n
    assert "educational reminder" in i18n
    assert ".sdd-plan-rule" in css
