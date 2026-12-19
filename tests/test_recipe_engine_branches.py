"""T-154 推荐引擎分支补充：非字典食材行、空忌口词、非正 limit 与同口味去重兜底。"""

from types import SimpleNamespace

from app.models import Recipe
from app.services.recipe_engine import (
    _has_avoid_term,
    _ingredient_names,
    recommend_recipes,
)


def test_ingredient_names_accepts_attribute_rows_and_dedupes() -> None:
    recipe = SimpleNamespace(
        ingredients=[
            SimpleNamespace(name=" 番茄 "),
            {"name": "番茄"},
            {"name": ""},
            None,
            {"name": "鸡蛋"},
        ]
    )
    assert _ingredient_names(recipe) == ["番茄", "鸡蛋"]


def test_ingredient_names_handles_missing_ingredients() -> None:
    assert _ingredient_names(SimpleNamespace(ingredients=None)) == []
    assert _ingredient_names(SimpleNamespace(ingredients=[])) == []


def test_has_avoid_term_ignores_blank_terms() -> None:
    recipe = SimpleNamespace(title="番茄炒蛋", ingredients=[{"name": "番茄"}])
    assert _has_avoid_term(recipe, ["", "   "]) is False
    assert _has_avoid_term(recipe, ["", "土豆"]) is False
    assert _has_avoid_term(recipe, ["", "番茄"]) is True


def test_recommend_recipes_returns_empty_for_non_positive_limit() -> None:
    recipes = [Recipe(id=1, title="番茄炒蛋", ingredients=[{"name": "番茄"}])]
    assert recommend_recipes(recipes, ["番茄"], limit=0) == []
    assert recommend_recipes(recipes, ["番茄"], limit=-3) == []


def test_diversify_still_fills_limit_when_all_flavors_are_the_same() -> None:
    recipes = [
        Recipe(
            id=1,
            title="咸鲜一号",
            ingredients=[{"name": "番茄"}],
            flavor_tags=["咸鲜"],
            time_minutes=10,
        ),
        Recipe(
            id=2,
            title="咸鲜二号",
            ingredients=[{"name": "番茄"}],
            flavor_tags=["咸鲜"],
            time_minutes=20,
        ),
    ]
    result = recommend_recipes(recipes, ["番茄"], limit=2, diversify=True)
    assert [row["recipe"].id for row in result] == [1, 2]
    assert len(result) == 2
    # 即使口味键相同，used 里的键没有可用的不同项时仍按剩余顺序补齐，不提前截断。
    same_flavor = recommend_recipes(recipes, ["番茄"], limit=2, diversify=False)
    assert [row["recipe"].id for row in same_flavor] == [1, 2]
