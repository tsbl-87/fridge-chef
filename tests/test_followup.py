"""回答收尾追问：有自然延伸才问，已经问过或有医疗红线时不问。"""

from __future__ import annotations

import pytest

from app.services.followup import suggest_followup


def test_followup_matches_natural_next_step_for_tool() -> None:
    question = suggest_followup(
        "推荐几道菜",
        ["recommend_recipes"],
        "这三道菜都适合你，做法简单。",
    )
    assert question == "要不要我挑其中一道，展开详细做法？"


def test_followup_returns_at_most_one_question_for_multiple_tools() -> None:
    question = suggest_followup(
        "记一下午餐，再看看今天还能吃多少",
        ["log_meal", "get_daily_progress"],
        "午餐已记录，今天还剩 500 kcal。",
    )
    assert question == "要不要我按剩余额度，推荐下一餐？"
    assert question.count("？") == 1


@pytest.mark.parametrize(
    "text",
    [
        "这三道菜适合你，要不要我展开做法？",
        "这三道菜适合你，要不要我展开做法",
        "这三道菜适合你，需要我展开做法吗",
        "请选择【居家健身】或【健身房健身】。",
    ],
)
def test_followup_does_not_add_second_question(text: str) -> None:
    assert suggest_followup("推荐几道菜", ["recommend_recipes"], text) == ""


def test_followup_skips_medical_redline_and_emergency() -> None:
    redline = "请及时咨询专业医生或注册营养师，我无法提供医疗诊断与治疗方案"
    assert suggest_followup("胸痛吃什么", ["search_food_data"], redline) == ""
    assert suggest_followup("这个能吃吗", ["get_health_rules"], "如果症状加重，请立即就医。") == ""


def test_standard_nutrition_disclaimer_does_not_block_natural_followup() -> None:
    question = suggest_followup(
        "100 克鸡胸肉有多少蛋白质",
        ["query_nutrition"],
        "100 克鸡胸肉约含 31 克蛋白质，数值仅供参考，不构成医疗建议。",
    )
    assert question == "要不要我把这个数值和你今天的摄入对一下？"


def test_url_query_mark_is_not_treated_as_a_question() -> None:
    question = suggest_followup(
        "查一下鸡胸肉的营养数据",
        ["search_food_data"],
        "来源：https://example.com/food?fdc_id=123，每 100 克约 31 克蛋白质。",
    )
    assert question == "要不要我把这个数值和你今天的摄入对一下？"


def test_no_followup_without_a_natural_extension() -> None:
    assert suggest_followup("继续聊", [], "好的。") == ""
    assert suggest_followup("我的饮食方向是什么", ["get_fitness_profile"], "你的方向是普通。") == ""
    assert suggest_followup("记住我不吃香菜", ["remember_user_fact"], "已经记住。") == ""
    assert suggest_followup("查一下这个食物", ["search_food_data"], "没有找到这个食物的数据。") == ""


def test_no_followup_when_user_asked_not_to_ask() -> None:
    assert (
        suggest_followup(
            "直接回答，别问了",
            ["query_nutrition"],
            "100 克米饭约 116 kcal。",
        )
        == ""
    )


def test_meal_plan_followup_is_left_to_card_when_card_asks() -> None:
    assert (
        suggest_followup(
            "下周三餐",
            ["build_meal_plan"],
            "已经生成 7 天餐单。",
            has_meal_plan_card=True,
        )
        == ""
    )
    assert (
        suggest_followup(
            "下周三餐",
            ["build_meal_plan"],
            "已经生成 7 天餐单。",
        )
        == "需要我按这份餐单整理采购清单吗？"
    )


def test_merged_tool_names_keep_natural_followups() -> None:
    assert (
        suggest_followup("这周吃得怎么样", ["get_health_report"], "这周日均 1800 kcal。")
        == "要不要我根据这份记录，帮你调整接下来的饮食？"
    )
    assert (
        suggest_followup("100 克鸡胸肉有多少蛋白质", ["lookup_nutrition"], "约 31 克蛋白质。")
        == "要不要我把这个数值和你今天的摄入对一下？"
    )
    assert (
        suggest_followup("查一下这道菜的做法", ["web_lookup"], "找到 3 个公开来源。")
        == "要不要我把这些信息整理成一份可执行清单？"
    )
