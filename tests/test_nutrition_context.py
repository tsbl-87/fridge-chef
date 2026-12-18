"""v3.2 验收：普通 / 健身 / 医疗人群的个人营养上下文、忌口和迁移。"""

from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel, select

from app.database import init_db
from app.models import User
from app.schemas import ProfileOut, ProfileUpdate
from app.services.fitness import apply_profile_direction
from app.services.llm import LLMClient
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_research import build_recipe_search_query, search_recipe_references
from app.services.web import WebError


def _user(**kwargs) -> User:
    values = dict(
        username="fit",
        password_hash="x",
        sex="male",
        age=25,
        height_cm=175.0,
        weight_kg=70.0,
        activity_level="moderate",
        goal="gain_muscle",
        fitness_goals=["gain_muscle"],
    )
    values.update(kwargs)
    return User(**values)


def test_general_user_gets_balanced_home_cooking_guidance() -> None:
    context = build_nutrition_context(_user(goal="maintain", fitness_goals=[]))
    assert context.direction == "healthy"
    assert "营养均衡" in context.prompt
    assert "不默认限定家常菜" in context.prompt
    assert "2844" not in context.prompt


def test_fitness_user_gets_tdee_based_calories_and_macros() -> None:
    context = build_nutrition_context(_user())
    assert context.direction == "fitness"
    assert context.daily_calorie_target == 2844
    assert context.protein_target_g == 126
    assert context.fat_target_g == 79
    assert context.carbs_target_g == 407
    assert context.meal_kcal_min == 711
    assert context.meal_kcal_max == 995
    assert "2844" in context.prompt and "126" in context.prompt
    assert "以营养均衡为基础" in context.prompt
    assert "增肌" in context.prompt
    assert "全天总热量" in context.prompt


def test_goal_override_uses_that_goal_and_keeps_medical_first() -> None:
    override = build_nutrition_context(
        _user(goal="maintain", fitness_goals=[]), goal_override="lose_fat"
    )
    assert override.direction == "fitness"
    assert override.daily_calorie_target == 2194
    assert "减脂" in override.prompt

    medical = _user(
        goal="maintain",
        fitness_goals=[],
        allergens=["花生"],
        dietary_restrictions=["素食"],
        medical_notes="糖尿病：避免含糖饮料",
    )
    apply_profile_direction(medical, "medical")
    context = build_nutrition_context(medical, goal_override="gain_muscle")
    assert context.direction == "medical"
    assert set(context.avoid_terms) >= {"花生", "素食"}
    assert "糖尿病：避免含糖饮料" in context.prompt
    assert "优先" in context.prompt
    assert "不诊断、不开药、不替代医生" in context.prompt


def test_profile_schema_holds_restrictions_and_notes() -> None:
    payload = ProfileUpdate(
        sex="male", age=25, height_cm=175, weight_kg=70, activity_level="moderate",
        allergens=["Peanut"], dietary_restrictions=["不吃牛肉", "低糖"],
        medical_notes=" 医嘱：避免含酒精饮料 ",
    )
    assert payload.dietary_restrictions == ["不吃牛肉", "低糖"]
    assert payload.medical_notes.strip() == "医嘱：避免含酒精饮料"
    dump = payload.model_dump()
    dump.update(goal="maintain", fitness_goals=[], taste_prefs=[], direction="healthy")
    out = ProfileOut(**dump)
    assert out.allergens == ["Peanut"]
    assert out.dietary_restrictions == ["不吃牛肉", "低糖"]
    assert out.medical_notes.strip() == "医嘱：避免含酒精饮料"


def test_sqlite_migration_adds_dietary_and_medical_fields(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old-diet.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            'CREATE TABLE "user" (id INTEGER PRIMARY KEY, username VARCHAR NOT NULL, '
            "password_hash VARCHAR NOT NULL, goal VARCHAR)"
        )
        conn.exec_driver_sql(
            'INSERT INTO "user" (id, username, password_hash, goal) '
            "VALUES (1, 'old', 'x', 'maintain')"
        )
    init_db(engine)
    with engine.connect() as conn:
        columns = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(user)")]
        assert "dietary_restrictions" in columns
        assert "medical_notes" in columns


def test_recipe_research_builds_query_and_drops_failed_search(monkeypatch) -> None:
    assert build_recipe_search_query(["鸡蛋"], ["番茄"], "减脂") == "番茄 鸡蛋 -小说"

    def fake_search(query, max_results, timeout):
        assert query == "番茄 鸡蛋 -小说"
        assert max_results == 3
        return {"results": [
            {"title": "番茄炒蛋", "url": "https://example.test/a", "snippet": "做法"},
            {"title": "bad", "url": "javascript:alert(1)", "snippet": "x"},
        ]}

    monkeypatch.setattr("app.services.recipe_research.search_web", fake_search)
    rows = search_recipe_references(
        ingredients=["鸡蛋"], extra_ingredients=["番茄"], goal_label="减脂"
    )
    assert rows == [{"title": "番茄炒蛋", "url": "https://example.test/a", "snippet": "做法"}]

    def fail_search(*_args, **_kwargs):
        raise WebError("search down")

    monkeypatch.setattr("app.services.recipe_research.search_web", fail_search)
    assert search_recipe_references(ingredients=["鸡蛋"]) == []
