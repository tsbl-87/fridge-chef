"""小型防御/换算 helper 的表驱动分支测试（提高 coverage 的安全垫，不改生产阈值）。"""

from __future__ import annotations

import pytest

from app.models import Recipe
from app.services.fitness_plan import _rebalance_protein, _set_meal_portions
from app.services.voice_commands import (
    _clean_food_name,
    _cn_number,
    _infer_meal_type,
    _recipe_grams_per_serving,
    _unit_grams,
    read_request_meal_type,
)


@pytest.mark.parametrize(("raw", "expected"), [
    ("", None), ("2", 2.0), ("2.5", 2.5), ("半", 0.5), ("十", 10.0), ("十二", 12.0),
    ("二十", 20.0), ("二十三", 23.0), ("一", 1.0), ("零", 0.0), ("abc", None), ("一百", None),
])
def test_cn_number_table(raw, expected) -> None:
    assert _cn_number(raw) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("早餐吃了鸡蛋", "breakfast"), ("午饭面条", "lunch"), ("晚饭米饭", "dinner"), ("夜宵苹果", "snack"),
])
def test_infer_meal_type_known_words(text, expected) -> None:
    assert _infer_meal_type(text) == expected


def test_infer_meal_type_falls_back_by_hour(monkeypatch) -> None:
    import app.services.voice_commands as vc

    class FakeDT:
        hour = 8

        @classmethod
        def now(cls):
            return cls

    monkeypatch.setattr(vc, "datetime", FakeDT)
    assert vc._infer_meal_type("吃了一点东西") == "breakfast"
    FakeDT.hour = 12
    assert vc._infer_meal_type("吃了一点东西") == "lunch"
    FakeDT.hour = 18
    assert vc._infer_meal_type("吃了一点东西") == "dinner"
    FakeDT.hour = 22
    assert vc._infer_meal_type("吃了一点东西") == "snack"


@pytest.mark.parametrize(("raw", "expected"), [
    ("鸡蛋的了哦！", "鸡蛋"), ("一个苹果", "苹果"), (" 半碗米饭 ", "碗米饭"), ("", ""),
])
def test_clean_food_name_table(raw, expected) -> None:
    assert _clean_food_name(raw) == expected


def test_unit_grams_table() -> None:
    assert _unit_grams("克", 50) == 1.0
    assert _unit_grams("G", 50) == 1.0
    assert _unit_grams("公斤", 50) == 1000.0
    assert _unit_grams("杯", 50) == 250.0
    assert _unit_grams("份", 50) == 50.0
    assert _unit_grams("份", 0) == 100.0
    assert _unit_grams("勺", 50) == 10.0
    assert _unit_grams("未知", 50) == 50.0
    assert _unit_grams("未知", 0) == 100.0


@pytest.mark.parametrize(("ingredients", "servings", "expected"), [
    (None, 1, 30.0),
    (["not-a-dict"], 1, 30.0),
    ([{"name": "水", "amount": "200", "unit": "毫升"}], 2, 100.0),
    ([{"name": "米", "amount": "100g"}], 1, 100.0),
    ([{"name": "盐", "amount": "1小勺", "unit": "小勺"}], 1, 30.0),
    ([{"name": "油", "amount": "2勺", "unit": "勺"}], 1, 30.0),
    ([{"name": "鸡蛋", "amount": "2个", "unit": "个"}], 1, 100.0),
    ([{"name": "橙子", "amount": "2个", "unit": "个"}], 1, 200.0),
    ([{"name": "面包", "amount": "2片", "unit": "片"}], 1, 40.0),
    ([{"name": "葱", "amount": "2根", "unit": "根"}], 1, 160.0),
    ([{"name": "肉", "amount": "2块", "unit": "块"}], 1, 60.0),
    ([{"name": "奶", "amount": "2杯", "unit": "杯"}], 1, 500.0),
    ([{"name": "水", "amount": "2瓶", "unit": "瓶"}], 1, 1000.0),
    ([{"name": "米", "amount": "2千克", "unit": "千克"}], 1, 2000.0),
    ([{"name": "神秘", "amount": "适量", "unit": ""}], 1, 100.0),
])
def test_recipe_grams_per_serving_table(ingredients, servings, expected) -> None:
    recipe = Recipe(title="测试菜", servings=servings, ingredients=ingredients)
    assert _recipe_grams_per_serving(recipe) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("随便说说", None), ("把今天早餐读给我听", "breakfast"), ("念给我听午饭", "lunch"),
    ("朗读晚餐", "dinner"), ("读一下零食", "snack"), ("读给我听练后", "post_workout"),
    ("读给我听练前", "pre_workout"), ("读给我听吧", None),
])
def test_read_request_meal_type_table(text, expected) -> None:
    assert read_request_meal_type(text) == expected


def test_rebalance_protein_edge_paths() -> None:
    _rebalance_protein([], 100)
    _rebalance_protein([{"protein_g": 10}], 0)
    already = {"protein_g": 100, "protein_per_serving_g": 20, "recipe_servings": 5}
    _rebalance_protein([already], 103)
    assert already["protein_g"] == 100
    no_per = {"protein_g": 10, "protein_per_serving_g": 0, "recipe_servings": 1}
    _rebalance_protein([no_per], 50)
    assert no_per["protein_g"] == 10
    capped = {"protein_g": 20, "protein_per_serving_g": 20, "recipe_servings": 1}
    _rebalance_protein([capped], 120)
    assert capped["protein_g"] == 50.0
    item = {"protein_g": 20, "protein_per_serving_g": 20, "recipe_servings": 1}
    _rebalance_protein([item], 24)
    assert item["protein_g"] == pytest.approx(24.0, abs=0.2)


def test_set_meal_portions_missing_per_serving() -> None:
    entry = {"recipe_servings": 1, "calories_per_serving_kcal": 100, "protein_per_serving_g": None}
    _set_meal_portions(entry, 2)
    assert entry["calories_kcal"] == 200
    assert entry["protein_g"] is None
    assert entry["recipe_servings"] == 2.0


def test_max_gl_portion_and_rel_sq_edges() -> None:
    from app.services.fitness_plan import _max_portion_for_diabetes_gl, _rel_sq

    assert _max_portion_for_diabetes_gl({"gi_value": 50, "carbs_g": 30, "gl_per_serving": None}) is None
    assert _max_portion_for_diabetes_gl({"gi_value": 50, "carbs_g": 0, "gl_per_serving": 0}) == 3.0
    assert _max_portion_for_diabetes_gl({"gi_value": None, "carbs_g": 0}) == 3.0
    p = _max_portion_for_diabetes_gl({"gi_value": None, "carbs_g": 80})
    assert p is not None and p <= 0.5
    assert _rel_sq(5, 0) == 0.0 and _rel_sq(5, 10) == 0.25

