"""T-84 验收：每日健身建议（训练日 / 恢复日、每日提示、API / 工具）。"""

from datetime import date

import pytest

from app.models import User
from app.services import fitness_advice
from app.services.fitness_advice import (
    _allowed_level,
    _workout_for_scene,
    build_daily_advice,
    load_tips,
)
from app.services.tools import execute_tool


def test_tips_complete() -> None:
    tips = load_tips()
    assert len(tips["training"]) == 6
    assert len(tips["nutrition"]) == 6
    assert len(tips["recovery"]) >= 3
    assert all(len(v) >= 3 for v in tips["training"].values())
    assert all(len(v) >= 3 for v in tips["nutrition"].values())


def test_training_day_plan() -> None:
    # 2026-12-17 是周四，增肌的训练日
    plan = build_daily_advice("gain_muscle", on=date(2026, 12, 17))
    assert plan["goal_label"] == "增肌"
    assert plan["weekday"] == "周四"
    assert plan["is_rest_day"] is False
    assert plan["workout"]
    assert plan["total_minutes"] == sum(e["minutes"] for e in plan["workout"])
    assert all(e["goal_fit"] > 0 for e in plan["workout"])
    assert all(k in plan["advice"] for k in ("training", "nutrition", "recovery"))
    assert plan["advice"]["training"] and plan["advice"]["nutrition"]
    assert "仅供参考" in plan["disclaimer"]


def test_rest_day_uses_stretch() -> None:
    # 2026-12-20 是周日，增肌的恢复日
    plan = build_daily_advice("gain_muscle", on=date(2026, 12, 20))
    assert plan["is_rest_day"] is True
    assert "恢复" in plan["focus"]
    assert plan["workout"]
    assert all(e["category"] == "拉伸" for e in plan["workout"])
    assert "休息" in plan["advice"]["training"] or "恢复" in plan["advice"]["training"]


def test_daily_rotation_and_filters() -> None:
    a = build_daily_advice("lose_fat", on=date(2026, 12, 17))
    b = build_daily_advice("lose_fat", on=date(2026, 12, 18))
    assert a["advice"]["nutrition"] != b["advice"]["nutrition"] or a["workout"] != b["workout"]
    # 同一天可复现
    assert a == build_daily_advice("lose_fat", on=date(2026, 12, 17))
    beginner = build_daily_advice("gain_muscle", on=date(2026, 12, 17), level="beginner")
    assert all(e["difficulty"] != "进阶" for e in beginner["workout"])
    short = build_daily_advice("gain_muscle", on=date(2026, 12, 17), max_time_minutes=15)
    assert short["total_minutes"] <= 15


def test_daily_advice_tool() -> None:
    user = User(username="日日练", password_hash="x", goal="gain_muscle")
    result = execute_tool(
        "get_fitness_advice",
        {"mode": "daily", "date": "2026-12-17", "level": "beginner"},
        current_user=user,
        session=None,
    )
    assert result["date"] == "2026-12-17"
    assert result["goal"] == "gain_muscle"
    assert result["workout"]
    bad = execute_tool(
        "get_fitness_advice", {"mode": "daily", "date": "不是日期"},
        current_user=user, session=None,
    )
    assert "error" in bad


def test_allowed_level_maps_to_difficulty_sets_and_rejects_unknown() -> None:
    assert _allowed_level(None) is None
    assert _allowed_level("beginner") == {"入门"}
    assert _allowed_level("intermediate") == {"入门", "进阶"}
    with pytest.raises(ValueError, match="未知水平"):
        _allowed_level("expert")


def test_daily_advice_rejects_unknown_goal() -> None:
    with pytest.raises(ValueError, match="未知目标"):
        build_daily_advice("bulk_forever", on=date(2026, 12, 17))


def test_explicit_scene_returns_only_that_scene_plan() -> None:
    plan = build_daily_advice("maintain", on=date(2026, 12, 17), scene="gym")
    assert plan["scene"] == "gym" and plan["scene_label"] == "健身房健身"
    assert plan["scene_choice_required"] is False
    assert [item["scene"] for item in plan["plans"]] == ["gym"]
    assert plan["workout"] == plan["plans"][0]["workout"]
    assert plan["workout"]


def test_workout_for_scene_handles_empty_pools(monkeypatch) -> None:
    monkeypatch.setattr(
        fitness_advice, "recommend_exercises", lambda *args, **kwargs: {"exercises": []}
    )
    workout, total, focus = _workout_for_scene(
        "gain_muscle",
        date(2026, 12, 17),
        training_day=True,
        level=None,
        max_time_minutes=None,
        scene="home",
    )
    assert (workout, total, focus) == ([], 0, "训练日")

    monkeypatch.setattr(fitness_advice, "load_exercises", lambda: [])
    workout, total, focus = _workout_for_scene(
        "gain_muscle",
        date(2026, 12, 20),
        training_day=False,
        level=None,
        max_time_minutes=None,
        scene="home",
    )
    assert (workout, total, focus) == ([], 0, "恢复日")


def test_rest_day_stretches_respect_level_and_rotation() -> None:
    begin = build_daily_advice("gain_muscle", on=date(2026, 12, 20), level="beginner")
    assert begin["is_rest_day"] is True
    assert begin["workout"] and all(item["difficulty"] == "入门" for item in begin["workout"])
    assert all(item["reason"].startswith("恢复日") for item in begin["workout"])
    # 同一天结果可直接复用；换一天拉伸顺序/建议轮换。
    assert begin == build_daily_advice("gain_muscle", on=date(2026, 12, 20), level="beginner")
    next_week = build_daily_advice("gain_muscle", on=date(2026, 12, 27), level="beginner")
    assert next_week["is_rest_day"] is True
    assert next_week["workout"] and next_week["advice"]["recovery"]
