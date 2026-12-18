"""T-16 推荐引擎单测：匹配 / 排序 / 缺料 / 目标 / 口味 / 预算。"""

from app.models import Recipe
from app.services.recipe_engine import (
    goal_fit,
    match_recipe,
    rating_norm,
    recommend_recipes,
    taste_fit,
)


def make_recipe(
    title: str,
    ingredients: list[str],
    *,
    time: int = 10,
    kcal: int = 300,
    protein: float = 20,
    goal_tags: list[str] | None = None,
    flavors: list[str] | None = None,
    tasty: float = 4.0,
    rating_avg: float | None = None,
    rating_count: int = 0,
    allergens: list[str] | None = None,
) -> Recipe:
    return Recipe(
        title=title,
        ingredients=[{"name": n, "amount": "1", "unit": "份"} for n in ingredients],
        steps=["一", "二", "三"],
        time_minutes=time,
        calories_kcal=kcal,
        protein_g=protein,
        goal_tags=goal_tags or [],
        flavor_tags=flavors or [],
        tasty_score=tasty,
        rating_avg=rating_avg,
        rating_count=rating_count,
        allergens=allergens or [],
    )


def test_match_and_missing() -> None:
    r = make_recipe("番茄炒蛋", ["番茄", "鸡蛋", "葱"])
    matched, missing, score = match_recipe(r, ["鸡蛋", "番茄"])
    assert matched == ["番茄", "鸡蛋"]
    assert missing == ["葱"]
    assert round(score, 3) == 0.667


def test_sort_and_limit() -> None:
    a = make_recipe("A 全匹配", ["鸡蛋", "番茄"])
    b = make_recipe("B 半匹配", ["鸡蛋", "牛肉"])
    c = make_recipe("C 不匹配", ["龙虾", "土豆"])
    rows = recommend_recipes([c, b, a], ["鸡蛋", "番茄"], limit=2)
    assert [r["recipe"].title for r in rows] == ["A 全匹配", "B 半匹配"]
    assert rows[0]["match_score"] == 1.0


def test_time_filter() -> None:
    a = make_recipe("快手", ["鸡蛋"], time=10)
    b = make_recipe("慢炖", ["鸡蛋"], time=50)
    rows = recommend_recipes([a, b], ["鸡蛋"], max_time_minutes=20)
    assert [r["recipe"].title for r in rows] == ["快手"]


def test_goal_fit_and_sort() -> None:
    high = make_recipe("高蛋白", ["鸡蛋"], protein=30, kcal=300)
    low = make_recipe("低蛋白", ["鸡蛋"], protein=10, kcal=300)
    assert goal_fit(high, "gain_muscle") > goal_fit(low, "gain_muscle")
    rows = recommend_recipes([low, high], ["鸡蛋"], goal="gain_muscle")
    assert rows[0]["recipe"].title == "高蛋白"
    assert goal_fit(make_recipe("x", ["a"], goal_tags=["lose_fat"]), "lose_fat") == 1.0


def test_taste_fit_and_weighting() -> None:
    spicy = make_recipe("香辣半匹配", ["鸡蛋", "牛肉"], flavors=["香辣"], tasty=4.5, rating_count=0)
    plain = make_recipe("清淡全匹配", ["鸡蛋", "番茄"], flavors=["清淡"], tasty=4.5)
    assert taste_fit(spicy, ["香辣"]) == 1.0
    assert taste_fit(plain, ["香辣"]) == 0.0
    rows = recommend_recipes(
        [plain, spicy], ["鸡蛋", "番茄"], taste_prefs=["香辣"], goal="gain_muscle"
    )
    assert rows[0]["recipe"].title == "香辣半匹配"


def test_extra_ingredients_wish_score() -> None:
    egg = make_recipe("鸡蛋菜", ["鸡蛋"], kcal=200)
    beef = make_recipe("牛肉菜", ["鸡蛋", "牛肉"], kcal=200)
    rows = recommend_recipes([egg, beef], ["鸡蛋"], extra_ingredients=["牛肉"], limit=2)
    by_name = {r["recipe"].title: r for r in rows}
    assert by_name["牛肉菜"]["wish_score"] == 1.0
    assert by_name["鸡蛋菜"]["wish_score"] == 0.0
    assert "牛肉" in by_name["牛肉菜"]["missing_ingredients"]
    assert rows[0]["recipe"].title == "牛肉菜"


def test_craving_budget() -> None:
    small = make_recipe("小份", ["鸡蛋"], kcal=250)
    big = make_recipe("大份", ["鸡蛋"], kcal=600)
    rows = recommend_recipes([big, small], ["鸡蛋"], craving=True, remaining_kcal=300)
    assert [r["recipe"].title for r in rows] == ["小份"]
    assert recommend_recipes([small], ["鸡蛋"], craving=True, remaining_kcal=0) == []


def test_rating_and_allergen_filter() -> None:
    r = make_recipe("花生鸡", ["鸡蛋"], rating_avg=4.8, rating_count=10, allergens=["peanut"])
    assert rating_norm(r) == 4.8 / 5
    assert recommend_recipes([r], ["鸡蛋"], exclude_allergens=["peanut"]) == []
    plain = make_recipe("普通", ["鸡蛋"], tasty=4.0)
    assert rating_norm(plain) == 4.0 / 5


def test_empty_recipes() -> None:
    assert recommend_recipes([], ["鸡蛋"]) == []


def test_avoid_ingredient_terms_filter_recipe_ingredients_and_name() -> None:
    peanut = make_recipe("花生鸡丁", ["花生", "鸡肉"])
    beef = make_recipe("番茄牛肉", ["番茄", "牛肉"])
    safe = make_recipe("番茄鸡蛋", ["番茄", "鸡蛋"])
    rows = recommend_recipes(
        [peanut, beef, safe],
        ["花生", "鸡肉", "番茄", "牛肉", "鸡蛋"],
        exclude_ingredient_terms=["花生", "不吃牛肉"],
    )
    assert [row["recipe"].title for row in rows] == ["番茄鸡蛋"]


def test_result_diversity_prefers_a_different_flavor_group_after_first_pick() -> None:
    spicy_a = make_recipe("A 香辣蛋", ["鸡蛋"], flavors=["香辣"])
    spicy_b = make_recipe("B 香辣蛋", ["鸡蛋"], flavors=["香辣"])
    light = make_recipe("C 清淡蛋", ["鸡蛋"], flavors=["清淡"])
    rows = recommend_recipes([spicy_a, spicy_b, light], ["鸡蛋"], limit=2)
    assert [row["recipe"].title for row in rows] == ["A 香辣蛋", "C 清淡蛋"]
