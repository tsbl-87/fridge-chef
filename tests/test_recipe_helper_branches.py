"""T-154 份量换算与缺料替代的边界分支：半个、非法份数、脏食材行和兜底建议。"""

from types import SimpleNamespace

import pytest

from app.services.recipe_helper import (
    _clean_names,
    _fallback_options,
    _parse_amount,
    scale_recipe,
    substitution_advice,
)


def _recipe(**overrides):
    values = {
        "id": 1,
        "title": "测试菜",
        "servings": 2,
        "ingredients": [],
        "calories_kcal": 200,
        "protein_g": 10,
        "carbs_g": 20,
        "fat_g": 5,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_parse_amount_supports_half_and_returns_none_for_unparsable_text() -> None:
    assert _parse_amount("半个") == (0.5, "个")
    assert _parse_amount("半") == (0.5, "")
    assert _parse_amount("一勺") == (None, "")
    assert _parse_amount("少许") == (None, "")
    assert _parse_amount(None) == (None, "")


def test_scale_recipe_rejects_non_positive_servings() -> None:
    with pytest.raises(ValueError, match="份数必须大于 0"):
        scale_recipe(_recipe(), 0)
    with pytest.raises(ValueError, match="份数必须大于 0"):
        scale_recipe(_recipe(), -1)


def test_scale_recipe_skips_malformed_and_blank_ingredient_rows() -> None:
    recipe = _recipe(
        ingredients=[
            "不是字典",
            {"name": "  ", "amount": "1 个"},
            {"name": "番茄", "amount": "半个", "unit": "个"},
            {"name": "盐", "amount": "少许"},
        ]
    )
    scaled = scale_recipe(recipe, 4)
    assert [row["name"] for row in scaled["ingredients"]] == ["番茄", "盐"]
    assert scaled["ingredients"][0]["scaled_amount"] == "1 个"
    assert scaled["ingredients"][0]["scalable"] is True
    assert scaled["ingredients"][1]["scalable"] is False
    assert scaled["factor"] == 2
    assert scaled["total_for_target"]["calories_kcal"] == 800


def test_clean_names_trims_dedupes_and_drops_blanks() -> None:
    assert _clean_names([" 葱 ", "葱", "", "   ", "姜", "姜"]) == ["葱", "姜"]
    assert _clean_names([]) == []


def test_fallback_options_are_different_for_seasoning_and_other_foods() -> None:
    seasoning = _fallback_options("盐")
    assert seasoning[0]["replace_with"] == "先省略或减量"
    assert "不要一次性加多" in seasoning[0]["note"]
    other = _fallback_options("火龙果")
    assert other[0]["replace_with"] == "告诉我你手边有什么"
    assert "没有固定" in other[0]["note"]


def test_substitution_advice_skips_non_dict_rows_and_uses_fallbacks() -> None:
    recipe = _recipe(
        ingredients=[
            "坏数据",
            {"name": "盐", "amount": "少许"},
            {"name": "火龙果", "amount": "1 个"},
            {"name": "葱", "amount": "1 根"},
        ]
    )
    advice = substitution_advice(recipe, ["葱"])
    assert advice["have"] == ["葱"]
    missing = {row["name"]: row["options"] for row in advice["missing"]}
    assert set(missing) == {"盐", "火龙果"}
    assert missing["盐"][0]["replace_with"] == "先省略或减量"
    assert missing["火龙果"][0]["replace_with"] == "告诉我你手边有什么"
    assert advice["all_available"] is False
    assert "过敏原" in advice["note"]
    assert substitution_advice(recipe, ["盐", "火龙果", "葱"])["all_available"] is True
