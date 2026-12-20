"""T-151 agent 菜谱工具：generate_recipe 草稿→save_custom_recipe→list_my_recipes。"""
from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Recipe, User
from app.services import ai_usage as ai_usage_service
from app.services import tools
from app.services.recipe_gen import RecipeDraft

DRAFT = {
    "title": "番茄牛腩",
    "description": "酸甜下饭",
    "ingredients": [
        {"name": "番茄", "amount": "2 个"},
        {"name": "牛腩", "amount": "300 g"},
    ],
    "steps": ["牛腩切块焯水", "番茄炒出汁", "加水炖煮 40 分钟"],
    "time_minutes": 60,
    "difficulty": "medium",
    "servings": 2,
    "calories_kcal": 420,
    "protein_g": 30.0,
}


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="菜谱工具用户", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        yield session, user
        session.close()
    engine.dispose()


def test_generate_save_and_list_recipe_tools(db, monkeypatch) -> None:
    session, user = db

    async def fake_generate(**kwargs):
        assert kwargs["ingredients"] == ["番茄", "牛腩"]
        usage = kwargs.get("on_usage")
        if usage is not None:
            usage("fake-vision-or-llm", {"prompt_tokens": 10, "completion_tokens": 20})
        return RecipeDraft.model_validate(DRAFT)

    async def no_quota(*_args, **_kwargs):
        return None

    async def no_usage(*_args, **_kwargs):
        return None

    monkeypatch.setattr(tools, "generate_recipe_draft", fake_generate)
    monkeypatch.setattr(tools, "search_recipe_references", lambda **_kw: [])
    monkeypatch.setattr(ai_usage_service, "enforce_ai_quota", no_quota)
    monkeypatch.setattr(tools, "record_ai_usage_async", no_usage)

    generated = tools.generate_recipe(
        current_user=user, session=session, ingredients=["番茄", "牛腩"], goal="maintain"
    )
    assert generated["saved"] is False
    assert generated["draft"]["title"] == "番茄牛腩"
    assert generated["draft"]["calories_kcal"] == 420
    assert "草稿" in generated["notice"]
    # generate 不写库
    assert session.exec(select(Recipe)).all() == []

    saved = tools.save_custom_recipe(
        current_user=user, session=session, draft=generated["draft"]
    )
    assert saved["saved"] is True and saved["title"] == "番茄牛腩"
    recipe = session.get(Recipe, saved["id"])
    assert recipe is not None
    assert recipe.owner_id == user.id and recipe.is_custom is True and recipe.source == "ai"
    assert recipe.calories_kcal == 420 and len(recipe.steps) == 3

    listed = tools.list_my_recipes(current_user=user, session=session)
    assert listed["count"] == 1
    assert listed["recipes"][0]["id"] == saved["id"]
    assert listed["recipes"][0]["title"] == "番茄牛腩"

    names = {item["function"]["name"] for item in tools.TOOLS}
    assert {"generate_recipe", "save_custom_recipe", "list_my_recipes"} <= names
    assert "generate_recipe" in tools.TOOL_FUNCTIONS


def test_save_custom_recipe_rejects_invalid_draft(db) -> None:
    session, user = db
    with pytest.raises(tools.ToolError):
        tools.save_custom_recipe(current_user=user, session=session, draft={"title": "坏草稿"})
    assert session.exec(select(Recipe)).all() == []


def test_list_my_recipes_only_lists_own(db) -> None:
    session, user = db
    other = User(username="别人菜谱用户", password_hash="x")
    session.add(other)
    session.commit()
    session.refresh(other)
    session.add(Recipe(title="别人的", owner_id=other.id, is_custom=True, source="ai"))
    session.add(Recipe(title="我的", owner_id=user.id, is_custom=True, source="ai"))
    session.commit()
    listed = tools.list_my_recipes(current_user=user, session=session)
    assert [recipe["title"] for recipe in listed["recipes"]] == ["我的"]
