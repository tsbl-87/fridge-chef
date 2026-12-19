"""T-154 运动推荐分支补充：评分加成、推荐理由、非法水平与时间上限边界。"""

import pytest

from app.services.exercise_engine import _reason, _score, recommend_exercises


def _exercise(**overrides):
    values = {
        "name": "测试动作",
        "goal_tags": ["gain_muscle"],
        "category": "力量",
        "equipment": "none",
        "difficulty": "入门",
        "minutes": 10,
        "calories_per_minute": 5,
        "steps": ["做一组"],
    }
    values.update(overrides)
    return values


def test_score_returns_negative_for_goal_missing_from_tags() -> None:
    assert _score({"goal_tags": []}, "gain_muscle") == -1.0
    assert _score({}, "lose_fat") == -1.0


def test_score_adds_body_recomp_and_maintain_stretch_bonuses() -> None:
    # 用第二目标位（基础分 0.88）观察加成，避免被 1.0 的上限吃掉。
    body_recomp = _exercise(goal_tags=["maintain", "body_recomp"], category="核心")
    assert _score(body_recomp, "body_recomp") == pytest.approx(0.96)
    stretch = _exercise(goal_tags=["gain_muscle", "maintain"], category="拉伸")
    assert _score(stretch, "maintain") == pytest.approx(0.96)
    # 减脂按每分钟消耗加分，封顶 0.1。
    cardio = _exercise(goal_tags=["maintain", "lose_fat"], category="有氧", calories_per_minute=50)
    assert _score(cardio, "lose_fat") == pytest.approx(0.88 + 0.1)


def test_reason_matches_goal_group() -> None:
    gains = _reason(_exercise(), "gain_muscle")
    assert gains.startswith("适合增肌") and "力量动作" in gains
    assert _reason(_exercise(), "gain_weight").startswith("适合增重")
    lose = _reason(_exercise(), "lose_fat")
    assert lose.startswith("适合减脂") and "饿肚子" in lose
    assert _reason(_exercise(), "lose_weight").startswith("适合减肥")
    assert _reason(_exercise(), "body_recomp").startswith("适合塑形")
    assert _reason(_exercise(), "maintain").startswith("适合保持状态")


def test_recommend_exercises_rejects_unknown_level() -> None:
    with pytest.raises(ValueError, match="未知水平"):
        recommend_exercises([], "gain_muscle", level="expert")


def test_time_limit_skips_too_long_then_stops_when_reached() -> None:
    rows = [
        _exercise(name="太长", minutes=40),
        _exercise(name="刚好", minutes=20),
        _exercise(name="后面还有", minutes=5),
    ]
    result = recommend_exercises(rows, "gain_muscle", max_time_minutes=20)
    assert [row["name"] for row in result["exercises"]] == ["刚好"]
    assert result["total_minutes"] == 20
    assert result["count"] == 1


def test_time_limit_skips_overflow_and_keeps_remaining_budget() -> None:
    rows = [
        _exercise(name="十分钟", minutes=10),
        _exercise(name="放不下", minutes=15),
        _exercise(name="再来十分钟", minutes=10),
        _exercise(name="已满", minutes=20),
    ]
    result = recommend_exercises(rows, "gain_muscle", max_time_minutes=20)
    assert [row["name"] for row in result["exercises"]] == ["十分钟", "再来十分钟"]
    assert result["total_minutes"] == 20
    assert all("reason" in row for row in result["exercises"])
