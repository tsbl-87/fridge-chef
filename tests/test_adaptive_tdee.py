"""T-146 自适应 TDEE：14 天摄入+体重反推、≤20% 夹取、7 天冷却、targets 来源/置信度。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import MealLog, User, WeightLog
from app.schemas import NutritionTargets
from app.services.adaptive_tdee import (
    calibrate_adaptive_tdee,
    calibrate_due_users,
)
from app.services.fitness import calculate_targets, targets_for_user

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


@pytest.fixture()
def engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _user(engine, name: str = "自适应用户") -> User:
    with Session(engine) as session:
        user = User(
            username=name,
            password_hash="x",
            sex="male",
            age=25,
            height_cm=175,
            weight_kg=70,
            activity_level="moderate",
            goal="maintain",
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        return user


def _seed_window(engine, user_id: int, *, days: int = 14, calories: int = 2000,
                 first_weight: float = 70.0, last_weight: float = 69.5) -> None:
    with Session(engine) as session:
        for i in range(days):
            session.add(
                MealLog(
                    user_id=user_id,
                    dish_name="测试餐",
                    calories_kcal=calories,
                    protein_g=30,
                    eaten_at=datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
                    - timedelta(days=days - 1 - i),
                )
            )
        session.add(
            WeightLog(
                user_id=user_id,
                weight_kg=first_weight,
                recorded_at=datetime(2026, 12, 6, 8, 0, tzinfo=UTC),
            )
        )
        session.add(
            WeightLog(
                user_id=user_id,
                weight_kg=last_weight,
                recorded_at=datetime(2026, 12, 19, 8, 0, tzinfo=UTC),
            )
        )
        session.commit()


def test_adaptive_tdee_matches_14_day_formula_and_targets(engine) -> None:
    user = _user(engine)
    formula = calculate_targets("male", 25, 175, 70, "moderate", "maintain")["tdee"]
    _seed_window(engine, user.id)  # 2026-12-06 .. 2026-12-19
    with Session(engine) as session:
        db_user = session.get(User, user.id)
        counts = calibrate_due_users(session, now=NOW)
        session.refresh(db_user)
        assert counts["updated"] == 1
        # 2000 + (70.0-69.5)*7700/14 = 2275
        assert db_user.adaptive_tdee_kcal == pytest.approx(2275.0)
        assert db_user.tdee_confidence == "high"
        targets = targets_for_user(db_user)
        assert targets is not None
        assert targets["tdee_source"] == "adaptive"
        assert targets["confidence"] == "high"
        assert targets["tdee"] == pytest.approx(2275.0)
        assert targets["formula_tdee"] == pytest.approx(formula)
        assert targets["formula_tdee"] != targets["tdee"]
        assert targets["calorie_target_kcal"] == round(2275 + targets["mode_adjust_kcal"])
        assert NutritionTargets.model_validate(targets).tdee_source == "adaptive"
        # 同一周内再次 run 不更新
        again = calibrate_due_users(session, now=NOW + timedelta(days=1))
        assert again["skipped"] == 1 and again["updated"] == 0


def test_insufficient_data_falls_back_to_formula(engine) -> None:
    user = _user(engine, "自适应数据不足")
    _seed_window(engine, user.id, days=9)  # <10 天
    with Session(engine) as session:
        db_user = session.get(User, user.id)
        result = calibrate_adaptive_tdee(session, db_user, now=NOW)
        assert result["status"] == "insufficient"
        assert db_user.adaptive_tdee_kcal is None
        targets = targets_for_user(db_user)
        assert targets is not None and targets["tdee_source"] == "formula"
        assert targets["confidence"] == "low"


def test_adaptive_tdee_is_clamped_to_20_percent(engine) -> None:
    user = _user(engine, "自适应夹取用户")
    _seed_window(engine, user.id, first_weight=80.0, last_weight=60.0)
    formula = calculate_targets("male", 25, 175, 70, "moderate", "maintain")["tdee"]
    with Session(engine) as session:
        db_user = session.get(User, user.id)
        result = calibrate_adaptive_tdee(session, db_user, now=NOW)
        assert result["status"] == "updated" and result["clamped"] is True
        assert db_user.adaptive_tdee_kcal == pytest.approx(round(formula * 1.2, 1))
        targets = targets_for_user(db_user)
        assert targets is not None
        assert any("±20% 收敛" in note for note in targets["notes"])
        assert targets["tdee"] == pytest.approx(round(formula * 1.2, 2))
