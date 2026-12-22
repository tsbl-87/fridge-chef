"""菜谱替代食材纯 helper 的分支测试（内存 SQLite，不联网）。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import Recipe, User
from app.services import recipe_replace as rr
from app.services.food_nutrition import find_food, seed_food_nutrition


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_food_nutrition(session)
        yield session
    engine.dispose()


def test_find_ingredient_index_branches() -> None:
    recipe = Recipe(title="t", ingredients=["bad", {"name": "鸡蛋"}, {"name": "鸡胸肉"}])
    assert rr._find_ingredient_index(recipe, "") is None
    assert rr._find_ingredient_index(recipe, "鸡蛋") == 1
    assert rr._find_ingredient_index(recipe, "鸡胸") == 2
    assert rr._find_ingredient_index(recipe, "鸡") == 1
    assert rr._find_ingredient_index(recipe, "牛奶") is None
    assert rr._find_ingredient_index(Recipe(title="e", ingredients=None), "鸡蛋") is None


@pytest.mark.parametrize(("row", "expected"), [
    ({"amount": "适量"}, 100.0), ({"amount": ""}, 100.0), ({"amount": "abc"}, 100.0),
    ({"amount": "100", "unit": "克"}, 100.0), ({"amount": "100", "unit": "G"}, 100.0),
    ({"amount": "1", "unit": "kg"}, 1000.0), ({"amount": "0.5", "unit": "千克"}, 500.0),
    ({"amount": "2", "unit": "根"}, 160.0), ({"amount": "3", "unit": "勺"}, 30.0),
    ({"amount": "2", "unit": "个"}, 200.0), ({"amount": "2", "unit": ""}, 200.0),
    ({"amount": "2", "unit": "未知单位"}, 200.0),
])
def test_grams_for_table(row, expected) -> None:
    food = SimpleNamespace(serving_grams=100.0)
    assert rr._grams_for(row, food) == expected


def test_grams_for_zero_serving_fallbacks() -> None:
    food = SimpleNamespace(serving_grams=None)
    assert rr._grams_for({"amount": "适量"}, food) == 100.0
    assert rr._grams_for({"amount": "2", "unit": "个"}, food) == 200.0


def test_blocked_for_chronic_branches() -> None:
    safe = SimpleNamespace(added_sugar_g=1, gi_value=30, sodium_mg=10, purine_level="low", purine_mg=10, fat_g=2)
    assert rr._blocked_for_chronic(None, safe) is False
    assert rr._blocked_for_chronic(SimpleNamespace(chronic_tags=[]), safe) is False

    def u(tag):
        return SimpleNamespace(chronic_tags=[tag])

    assert rr._blocked_for_chronic(u("type2_diabetes"), SimpleNamespace(**{**vars(safe), "added_sugar_g": 20}))
    assert rr._blocked_for_chronic(u("type2_diabetes"), SimpleNamespace(**{**vars(safe), "gi_value": 80}))
    assert rr._blocked_for_chronic(u("hypertension"), SimpleNamespace(**{**vars(safe), "sodium_mg": 700}))
    assert rr._blocked_for_chronic(u("gout"), SimpleNamespace(**{**vars(safe), "purine_level": "high"}))
    assert rr._blocked_for_chronic(u("gout"), SimpleNamespace(**{**vars(safe), "purine_mg": 250}))
    assert rr._blocked_for_chronic(u("hyperlipidemia"), SimpleNamespace(**{**vars(safe), "fat_g": 25}))
    assert rr._blocked_for_chronic(u("hypertension"), safe) is False


def test_all_avoid_terms_includes_user_avoid_terms() -> None:
    user = User(username="avoid_user", password_hash="x", allergens=["牛奶"])
    terms = rr._all_avoid_terms(None, None)
    assert terms == []
    terms2 = rr._all_avoid_terms(["  ", "鸡蛋"], None)
    assert terms2 == ["鸡蛋"]
    assert isinstance(rr._all_avoid_terms([], user), list)


def test_apply_replacement_replaced_and_append(db) -> None:
    target = find_food(db, "鸡蛋")
    rep = find_food(db, "牛奶")
    assert target is not None and rep is not None
    recipe = Recipe(title="测试菜", servings=1, ingredients=[{"name": "鸡蛋", "amount": "100", "unit": "克"}],
                    calories_kcal=100, protein_g=10, carbs_g=1, fat_g=5)
    rows, new, old_grams = rr._apply_replacement(recipe, recipe.ingredients[0], target, rep)
    assert rows[0]["name"] == "牛奶" and rows[0]["unit"] == "克" and old_grams > 0
    assert new["calories_kcal"] >= 0
    missing_recipe = Recipe(title="空菜", servings=1, ingredients=[], calories_kcal=0, protein_g=0, carbs_g=0, fat_g=0)
    row = {"name": "不存在", "amount": "100", "unit": "克"}
    rows2, new2, _ = rr._apply_replacement(missing_recipe, row, target, rep)
    assert len(rows2) == 1 and rows2[0]["name"] == "牛奶"


def test_suggest_replacements_missing_target_branch(db) -> None:
    out = rr.suggest_replacements(db, "zzzz神秘食材")
    assert out["found_target"] is False and out["candidates"] == []
