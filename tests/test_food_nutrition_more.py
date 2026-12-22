"""food_nutrition 搜索/菜名估算/证据回退的补充边界测试（内存 SQLite，不联网）。"""

from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.services import food_nutrition as fn


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        fn.seed_food_nutrition(session)
        yield session
    engine.dispose()


def test_search_and_lookup_edge_branches(db) -> None:
    assert fn.search_foods(db, "") == []
    assert fn.search_foods(db, "zzzz") == []
    partial = fn.search_foods(db, "鸡")
    assert isinstance(partial, list)
    exact = fn.search_foods(db, "鸡蛋", limit=1)
    assert exact and exact[0].food_name == "鸡蛋"
    assert fn.lookup_nutrition(db, "zzzz")["found"] is False
    assert fn.lookup_nutrition(db, "鸡蛋", grams=50)["found"] is True
    # 包含多个匹配时 other_matches 分支。
    many = fn.lookup_nutrition(db, "酸奶和牛奶")
    assert many["found"] is True and "other_matches" in many
    assert fn.find_food(db, "鸡蛋") is not None and fn.find_food(db, "zzzz") is None


def test_match_foods_empty_and_alias_branches(db) -> None:
    assert fn.match_foods(db, "") == []
    assert fn.match_foods(db, "无糖酸奶")
    assert fn.match_foods(db, "酸奶")


def test_estimate_dish_profile_macro_combinations(db) -> None:
    a = fn.estimate_dish_profile(db, "米饭", calories_kcal=200, protein_g=5)
    b = fn.estimate_dish_profile(db, "米饭", calories_kcal=200, protein_g=5, carbs_g=30)
    c = fn.estimate_dish_profile(db, "米饭", calories_kcal=200, protein_g=5, fat_g=8)
    d = fn.estimate_dish_profile(db, "米饭", calories_kcal=200, protein_g=5, carbs_g=30, fat_g=8)
    for out in (a, b, c, d):
        assert out["carbs_g"] >= 0 and out["fat_g"] >= 0 and out["estimated"] is True
    # 显式字段覆盖 + GI 上限 + 嘌呤级别 fallback + 未知食物 groups=other。
    full = fn.estimate_dish_profile(
        db, "甜饮料", calories_kcal=150, protein_g=1, carbs_g=35, fat_g=0, fiber_g=0,
        added_sugar_g=30, sodium_mg=10, gi_value=130, purine_level="未知", purine_mg=5,
        food_groups=["vegetable", "not-a-group"],
    )
    assert full["gi_value"] == 110 and full["purine_level"] == "medium"
    assert full["fiber_g"] == 0 and full["added_sugar_g"] == 30
    other = fn.estimate_dish_profile(db, "zzqqxx", calories_kcal=100, protein_g=0)
    assert other["food_groups"] == ["other"]
    cake = fn.estimate_dish_profile(db, "蛋糕", calories_kcal=350, protein_g=5)
    assert cake["added_sugar_g"] > 0


def test_seed_with_custom_rows_and_empty_name(db) -> None:
    created = fn.seed_food_nutrition(db, [{"food_name": "测试新食物", "food_group": "other", "calories_kcal": 1}, {"food_name": ""}])
    assert created == 1
    again = fn.seed_food_nutrition(db, [{"food_name": "测试新食物", "source": "新来源"}])
    assert again == 0
    from sqlmodel import select

    from app.services.food_nutrition import FoodNutrition

    rows = db.exec(select(FoodNutrition).where(FoodNutrition.food_name == "测试新食物")).all()
    assert rows[0].food_group == "other"


def test_evidence_level_fallback_without_registry(monkeypatch) -> None:
    monkeypatch.setattr(fn, "_FOOD_SOURCES_CACHE", {})
    assert fn.evidence_level_for("某食物", "USDA FoodData Central FDC 1：desc") == "fdc_proxy"
    assert fn.evidence_level_for("某食物", "本地估算") == "local_estimate"
    assert fn.evidence_level_for("某食物", "") == "local_estimate"
