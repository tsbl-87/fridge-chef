"""测试夹具种子可重复执行；生产目录不再携带默认菜谱与食物库。"""

from pathlib import Path

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Recipe
from data.seed import load_recipes, seed_recipes


def test_production_data_directory_has_no_default_recipe_or_food_catalog(monkeypatch) -> None:
    root = Path(__file__).resolve().parents[1]
    assert not (root / "data" / "recipes.json").exists()
    assert not (root / "data" / "food_nutrition.json").exists()
    assert not (root / "data" / "food_sources.json").exists()
    monkeypatch.delenv("FRIDGECHEF_RECIPE_SEED_FILE", raising=False)
    monkeypatch.delenv("FRIDGECHEF_FOOD_CATALOG_FILE", raising=False)
    assert load_recipes() == []
    from app.services.food_nutrition import load_food_catalog

    assert load_food_catalog() == []


def test_recipes_json_has_at_least_30_valid_recipes() -> None:
    rows = load_recipes()
    assert len(rows) >= 30
    assert len({r["title"] for r in rows}) == len(rows)
    required = {
        "title", "description", "ingredients", "steps", "time_minutes",
        "difficulty", "servings", "calories_kcal", "protein_g", "goal_tags",
        "flavor_tags", "tasty_score", "allergens",
    }
    for row in rows:
        assert required <= set(row)
        assert row["title"] and row["ingredients"] and row["steps"]
        assert len(row["steps"]) >= 2
        assert row["difficulty"] in {"easy", "medium"}
        assert 0 <= row["tasty_score"] <= 5
        assert row["calories_kcal"] > 0 and row["protein_g"] >= 0


def test_seed_is_idempotent() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        n = len(load_recipes())
        created = seed_recipes(session)
        assert created == n
        assert len(session.exec(select(Recipe)).all()) == n
        assert seed_recipes(session) == 0
        assert len(session.exec(select(Recipe)).all()) == n
        all_recipes = session.exec(select(Recipe)).all()
        assert all(r.is_custom is False and r.owner_id is None for r in all_recipes)
        assert all(r.source == "builtin" for r in all_recipes)
