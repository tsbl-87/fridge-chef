"""餐单回复口径：喂给模型的工具结果不包含内部份数/每份换算，避免回答出现「几人份」。"""

from __future__ import annotations

from app.services.tools import tool_result_for_model, tool_result_to_json


def _meal(title: str) -> dict:
    return {
        "slot": "breakfast",
        "slot_label": "早餐",
        "title": title,
        "description": "示例",
        "recipe_id": 42,
        "recipe_servings": 3.0,
        "calories_per_serving_kcal": 300,
        "protein_per_serving_g": 12,
        "carbs_per_serving_g": 40,
        "fat_per_serving_g": 8,
        "target_kcal": 900,
        "calories_kcal": 900,
        "protein_g": 36,
        "carbs_g": 120,
        "fat_g": 24.0,
        "reason": "按你的目标组合",
    }


def test_meal_plan_model_view_strips_internal_portion_fields_but_keeps_totals() -> None:
    raw = {
        "scope": "week",
        "days": [{"date": "2026-12-27", "meals": [_meal("香蕉燕麦饼")], "totals": {"calories_kcal": 3512}}],
        "meals": [_meal("香蕉燕麦饼")],
        "summary": "示例",
    }
    clean = tool_result_for_model("build_meal_plan", raw)

    # 原始结构仍可用于页面/接口，不受展示层清理影响。
    assert raw["meals"][0]["recipe_servings"] == 3.0
    assert raw["days"][0]["meals"][0]["recipe_id"] == 42
    assert "recipe_servings" not in clean["meals"][0]
    assert "recipe_servings" not in clean["days"][0]["meals"][0]
    for key in (
        "recipe_id", "recipe_servings", "calories_per_serving_kcal",
        "protein_per_serving_g", "carbs_per_serving_g", "fat_per_serving_g",
    ):
        assert key not in clean["meals"][0]
        assert key not in clean["days"][0]["meals"][0]
    assert clean["meals"][0]["title"] == "香蕉燕麦饼"
    assert clean["meals"][0]["calories_kcal"] == 900
    assert clean["meals"][0]["protein_g"] == 36
    assert clean["days"][0]["meals"][0]["title"] == "香蕉燕麦饼"
    assert clean["days"][0]["totals"]["calories_kcal"] == 3512
    assert "一人一餐" in clean["presentation_note"] and "不要出现菜谱 id" in clean["presentation_note"]
    dumped = tool_result_to_json(clean)
    assert "recipe_servings" not in dumped and "calories_per_serving_kcal" not in dumped
    assert "香蕉燕麦饼" in dumped and "protein_g" in dumped


def test_other_tools_and_error_results_are_unchanged() -> None:
    recommend = {"recommendations": [{"recipe": {"title": "番茄鸡蛋", "servings": 2}}]}
    assert tool_result_for_model("recommend_recipes", recommend) is recommend
    failed = {"error": "先完善身体档案"}
    assert tool_result_for_model("build_meal_plan", failed) is failed
    assert tool_result_for_model("build_meal_plan", "not-a-dict") == "not-a-dict"
