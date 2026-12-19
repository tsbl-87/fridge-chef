"""T-154 健身餐单分支补充：各目标营养门槛、餐次适配与购物清单边界。"""

from types import SimpleNamespace

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import PantryItem, Recipe, ShoppingItem, User
from app.services import fitness_plan
from app.services.fitness_plan import (
    FitnessPlanError,
    _advice,
    _collect_shopping,
    _macro_score,
    _nutrition_ok,
    _portion_for,
    _slot_fit,
    _tier_label,
    build_fitness_meal_plan,
    save_shopping_items,
)


def _meal(**overrides):
    values = {
        "title": "测试菜",
        "meal_scenes": [],
        "tags": [],
        "calories_kcal": 300,
        "protein_g": 20.0,
        "carbs_g": 30.0,
        "fat_g": 10.0,
        "time_minutes": 20,
        "servings": 2,
        "ingredients": [],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _user(**overrides) -> User:
    values = {
        "username": "餐单边界测试",
        "password_hash": "x",
        "sex": "male",
        "age": 25,
        "height_cm": 175,
        "weight_kg": 70,
        "activity_level": "moderate",
        "goal": "gain_muscle",
        "fitness_goals": ["gain_muscle"],
    }
    values.update(overrides)
    return User(**values)


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_slot_fit_scores_fallback_when_no_breakfast_or_title_hint() -> None:
    assert _slot_fit(_meal(meal_scenes=["早餐"]), "breakfast") == 1.0
    quick = _meal(calories_kcal=320, time_minutes=15)
    assert _slot_fit(quick, "breakfast") == 0.45
    heavy = _meal(calories_kcal=600, time_minutes=15)
    assert _slot_fit(heavy, "breakfast") == 0.05

    assert _slot_fit(_meal(title="香蕉奶昔"), "snack") == 1.0
    assert _slot_fit(_meal(tags=["甜品"], calories_kcal=400), "snack") == 0.7
    assert _slot_fit(_meal(calories_kcal=200), "snack") == 0.45
    assert _slot_fit(_meal(calories_kcal=400), "snack") == 0.05

    # 正餐以外的未知餐次按正常适配，不误判成不适合。
    assert _slot_fit(_meal(), "lunch") == 1.0


@pytest.mark.parametrize(
    ("goal", "fit", "kcal", "protein", "expected"),
    [
        ("maintain", 0.0, 999, 0, True),
        ("lose_fat", 0.6, 450, 10, True),
        ("lose_fat", 0.6, 451, 10, False),
        ("lose_weight", 0.6, 300, 9.9, False),
        ("lose_weight", 0.59, 300, 30, False),
        ("gain_muscle", 0.6, 900, 15, True),
        ("gain_muscle", 0.6, 900, 14, False),
        ("gain_weight", 0.6, 100, 0, True),
        ("gain_weight", 0.1, 350, 12, True),
        ("gain_weight", 0.1, 349, 12, False),
        ("body_recomp", 0.8, 550, 0, True),
        ("body_recomp", 0.1, 300, 15, True),
        ("body_recomp", 0.8, 551, 30, False),
        ("body_recomp", 0.1, 300, 5, False),
        ("unknown_goal", 0.6, 0, 0, True),
        ("unknown_goal", 0.59, 0, 0, False),
    ],
)
def test_nutrition_ok_goal_specific_thresholds(goal, fit, kcal, protein, expected) -> None:
    recipe = _meal(calories_kcal=kcal, protein_g=protein)
    assert _nutrition_ok(recipe, goal, fit) is expected


def test_portion_rounding_and_tier_labels() -> None:
    assert _portion_for(_meal(calories_kcal=0), 500) == 1.0
    # 目标热量很高时封顶 2.5 份，很低时保底 0.5 份，按 0.5 份取整。
    assert _portion_for(_meal(calories_kcal=100), 5000) == 2.5
    assert _portion_for(_meal(calories_kcal=1000), 100) == 0.5
    assert _portion_for(_meal(calories_kcal=400), 600) == 1.5

    assert "收藏过" in _tier_label(0, "增肌")
    assert "口味" in _tier_label(1, "增肌")
    assert "通用" in _tier_label(2, "增肌")
    assert "补足" in _tier_label(9, "增肌")


def test_macro_score_handles_zero_calories_and_rewards_a_close_match() -> None:
    empty = _meal(calories_kcal=0, protein_g=0, carbs_g=0, fat_g=0)
    assert _macro_score(empty, 500, 30, 50, 15) == 0.0

    aligned = _meal(calories_kcal=500, protein_g=30, carbs_g=50, fat_g=15)
    assert _macro_score(aligned, 500, 30, 50, 15) == pytest.approx(1.0)
    off = _meal(calories_kcal=900, protein_g=5, carbs_g=100, fat_g=40)
    assert 0.0 <= _macro_score(off, 500, 30, 50, 15) < 1.0


def test_advice_covers_goal_scene_and_safety_floor_variants() -> None:
    targets = {"protein_target_g": 126, "adjusted_to_safety_floor": False}

    lose = _advice(_user(goal="lose_fat", fitness_scene="home"), "lose_fat", targets)
    assert any("热量缺口" in line for line in lose)
    assert any("居家" in line for line in lose)

    gain = _advice(_user(goal="gain_muscle", fitness_scene="gym"), "gain_muscle", targets)
    assert any("增肌 / 增重" in line for line in gain)
    assert any("健身房" in line for line in gain)

    keep = _advice(_user(goal="maintain"), "maintain", targets)
    assert any("低强度" in line for line in keep)

    floor = _advice(
        _user(goal="maintain", activity_level="unknown"),
        "maintain",
        {"protein_target_g": 126, "adjusted_to_safety_floor": True},
    )
    assert any("安全下限" in line for line in floor)
    assert any("活动量" in line for line in floor)


def test_collect_shopping_merges_amounts_approximates_and_pantry() -> None:
    first = _meal(
        id=1,
        title="同款鸡胸",
        servings=2,
        ingredients=[
            {"name": "鸡胸肉", "amount": "100 克"},
            {"name": "生抽", "amount": "1 勺"},
        ],
    )
    second = _meal(
        id=2,
        title="同款鸡胸",
        servings=2,
        ingredients=[
            {"name": "盐", "amount": "少许"},
            {"name": "生抽", "amount": "少许"},
        ],
    )
    meals = [
        {"recipe_id": 1, "recipe_servings": 1},
        {"recipe_id": 2, "recipe_servings": 1},
        {"recipe_id": 1, "recipe_servings": 1},
    ]
    shopping = _collect_shopping(meals, {1: first, 2: second}, ["鸡胸肉", "  "])

    items = {item["name"]: item for item in shopping["items"]}
    # 同一菜谱出现两次时来源只记一次；两次 1 勺合并为 2 勺。
    assert items["鸡胸肉"]["amount"] == "200"
    assert items["鸡胸肉"]["source_recipes"] == ["同款鸡胸"]
    assert items["鸡胸肉"]["in_pantry"] is True
    assert items["生抽"]["amount"] == "2"
    # 没有具体数值的「少许」单列，不伪造份量；已被数值项覆盖时不重复添加。
    assert items["盐"]["amount"] == "少许" and items["盐"]["unit"] == ""
    assert set(shopping["need_to_buy"]) == {"盐", "生抽"}
    assert shopping["already_at_home"] == ["鸡胸肉"]
    assert len(shopping["items"]) == 3


def test_plan_rejects_bad_scope_and_incomplete_profile(db_session) -> None:
    user = _user()
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    with pytest.raises(FitnessPlanError, match="scope"):
        build_fitness_meal_plan(db_session, user, scope="week")

    incomplete = _user(username="资料不全", sex=None)
    db_session.add(incomplete)
    db_session.commit()
    with pytest.raises(FitnessPlanError, match="完善健身档案"):
        build_fitness_meal_plan(db_session, incomplete)

    with pytest.raises(FitnessPlanError, match="meal_type"):
        build_fitness_meal_plan(db_session, user, scope="meal", meal_type="midnight_snack")


def test_plan_rejects_missing_nutrition_context_target(db_session, monkeypatch) -> None:
    user = _user()
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    monkeypatch.setattr(
        fitness_plan,
        "build_nutrition_context",
        lambda _user: SimpleNamespace(
            daily_calorie_target=None,
            protein_target_g=None,
            carbs_target_g=None,
            fat_target_g=None,
            meal_kcal_min=None,
            meal_kcal_max=None,
            avoid_terms=[],
        ),
    )
    with pytest.raises(FitnessPlanError, match="热量目标"):
        build_fitness_meal_plan(db_session, user)


def test_plan_skips_empty_slots_and_errors_without_any_recipe(db_session) -> None:
    user = _user()
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    with pytest.raises(FitnessPlanError, match="没有符合"):
        build_fitness_meal_plan(db_session, user)

    # 只有一道菜：选中的餐次用掉后，其它餐次没有候选就跳过，不重复用同一道菜。
    recipe = Recipe(
        id=1,
        title="唯一的一道菜",
        calories_kcal=900,
        protein_g=50,
        carbs_g=100,
        fat_g=30,
        time_minutes=10,
        meal_scenes=[],
        tags=[],
        servings=2,
        ingredients=[{"name": "鸡胸肉", "amount": "100 克"}],
    )
    db_session.add(recipe)
    db_session.commit()
    plan = build_fitness_meal_plan(db_session, user)
    assert 1 <= len(plan["meals"]) <= 4
    assert len({meal["recipe_id"] for meal in plan["meals"]}) == len(plan["meals"])
    assert plan["meals"][0]["recipe_id"] == 1


def test_save_shopping_items_skips_pantry_blank_and_duplicates(db_session) -> None:
    user = _user()
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    db_session.add(ShoppingItem(user_id=user.id, name="已有项", unit="克"))
    db_session.add(PantryItem(user_id=user.id, name="家里有"))
    db_session.commit()

    plan = {
        "shopping_list": {
            "items": [
                {"name": "家里有", "amount": "1", "unit": "个", "in_pantry": True},
                {"name": "   ", "amount": "1", "unit": "", "in_pantry": False},
                {"name": "已有项", "amount": "2", "unit": "克", "in_pantry": False},
                {"name": "牛奶", "amount": "2", "unit": "盒", "in_pantry": False},
                {"name": "牛奶", "amount": "9", "unit": "盒", "in_pantry": False},
            ]
        }
    }
    added = save_shopping_items(db_session, user, plan)
    assert [(row["name"], row["quantity"], row["unit"]) for row in added] == [("牛奶", "2", "盒")]
    assert added[0]["done"] is False

    names = db_session.exec(select(ShoppingItem.name)).all()
    assert sorted(names) == ["已有项", "牛奶"]
    assert save_shopping_items(db_session, user, plan) == []
