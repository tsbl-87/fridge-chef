"""T-84 验收：每日健身建议（训练日 / 恢复日、每日提示、API / 工具）。"""

from datetime import date

import pytest

from app.models import User
from app.services.fitness_advice import (
    TRAINING_WEEKDAYS,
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
        "get_daily_fitness_advice",
        {"date": "2026-12-17", "level": "beginner"},
        current_user=user,
        session=None,
    )
    assert result["date"] == "2026-12-17"
    assert result["goal"] == "gain_muscle"
    assert result["workout"]
    bad = execute_tool(
        "get_daily_fitness_advice", {"date": "不是日期"},
        current_user=user, session=None,
    )
    assert "error" in bad
