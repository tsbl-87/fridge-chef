"""聊天周餐意图识别：覆盖自然说法，同时不误伤普通问答。"""

from __future__ import annotations

import pytest

from app.services.meal_plan_intent import detect_meal_plan_intent


@pytest.mark.parametrize(
    ("message", "start", "day_type"),
    [
        ("帮我规划下周三餐", "next_week", None),
        ("帮我规划下周一日三餐", "next_week", None),
        ("安排一下下周的早餐午餐晚餐", "next_week", None),
        ("下周吃什么", "next_week", None),
        ("帮我安排下周的饮食", "next_week", None),
        ("下周训练日吃什么", "next_week", "training"),
        ("这周三餐怎么安排", "this_week", None),
        ("给我一份一周食谱", "today", None),
        ("未来七天吃什么", "today", None),
        ("帮我安排一周食谱，周三有饭局", "today", None),
    ],
)
def test_week_meal_plan_requests(message: str, start: str, day_type: str | None) -> None:
    intent = detect_meal_plan_intent(message)
    assert intent is not None
    assert intent.scope == "week"
    assert intent.start == start
    assert intent.day_type == day_type
    arguments = intent.tool_arguments()
    assert arguments["scope"] == "week" and arguments["start"] == start
    if day_type:
        assert arguments["day_type"] == day_type
    else:
        assert "day_type" not in arguments


@pytest.mark.parametrize(
    "message",
    [
        "今天吃什么？",
        "帮我规划一下明天的饮食安排",
        "下周饮食要注意什么",
        "一周吃了什么",
        "一周吃几次鱼",
        "上周复盘一下我的饮食",
        "帮我记一下一周的饮食",
        "推荐一道番茄炒蛋",
        "",
    ],
)
def test_non_plan_messages_are_not_intercepted(message: str) -> None:
    assert detect_meal_plan_intent(message) is None


def test_preferences_and_refresh_are_parsed() -> None:
    intent = detect_meal_plan_intent("帮我重新规划下周的三餐，要求更省钱、更快手、食材家常")
    assert intent is not None
    assert intent.start == "next_week"
    assert intent.preferences == ("budget", "quick")
    assert intent.refresh is False
    assert intent.tool_arguments()["preferences"] == ["budget", "quick"]

    light = detect_meal_plan_intent("规划一周低卡清淡的三餐")
    assert light is not None and light.preferences == ("light",)

    refresh = detect_meal_plan_intent("帮我换一批菜，重新规划下周的三餐")
    assert refresh is not None and refresh.refresh is True
    assert refresh.start == "next_week" and refresh.preferences == ()
