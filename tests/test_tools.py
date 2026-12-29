"""T-19 验收：7 个基础工具、用户隔离、参数校验。"""

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import PantryItem, Recipe, Reminder, ShoppingItem, User
from app.services.tools import (
    CHAT_TOOLS,
    TOOL_FUNCTIONS,
    TOOLS,
    execute_tool,
)
from data.seed import seed_recipes


def _session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    seed_recipes(session)
    return session


def _user(session: Session, name: str = "龙") -> User:
    user = User(username=name, password_hash="x")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_tool_schemas() -> None:
    names = {t["function"]["name"] for t in TOOLS}
    assert names == set(TOOL_FUNCTIONS)
    assert names == {
        "recommend_recipes", "get_recipe", "add_shopping_items", "create_reminder",
        "get_fitness_profile", "log_meal", "log_weight",
        "set_fitness_scene", "set_fitness_goals", "set_health_mode",
        "generate_recipe", "save_custom_recipe", "list_my_recipes",
        "get_day_targets",
        "log_exercise", "replace_recipe_ingredient", "build_meal_plan",
        "get_health_report", "lookup_nutrition", "web_lookup",
        "get_fitness_advice", "health_rules", "manage_memory", "update_diet_profile",
    }
    chat_names = {t["function"]["name"] for t in CHAT_TOOLS}
    assert len(names) == len(chat_names) == len(TOOL_FUNCTIONS) == 24
    assert chat_names == names
    for legacy in (
        "get_daily_progress", "get_weekly_report", "get_monthly_report",
        "query_nutrition", "search_food_data", "web_search", "fetch_webpage",
        "remember_user_fact", "forget_user_memory", "recommend_exercises",
        "get_daily_fitness_advice", "get_health_rules", "get_risk_review",
        "set_chronic_tags",
    ):
        assert legacy not in names
        assert legacy not in TOOL_FUNCTIONS
    assert all(t["function"]["parameters"]["type"] == "object" for t in TOOLS)
    assert all("user_id" not in t["function"]["parameters"]["properties"] for t in TOOLS)


def test_pantry_tools_are_no_longer_exposed() -> None:
    session = _session()
    me = _user(session, "龙")
    for removed in ("get_pantry", "add_pantry_items", "remove_pantry_item"):
        assert removed not in TOOL_FUNCTIONS
        assert "error" in execute_tool(removed, {}, current_user=me, session=session)


def test_recommend_and_get_recipe() -> None:
    session = _session()
    me = _user(session)
    result = execute_tool(
        "recommend_recipes",
        {"limit": 3, "extra_ingredients": ["番茄", "鸡蛋"]},
        current_user=me, session=session,
    )
    assert result["count"] == 3
    recs = result["recommendations"]
    assert recs[0]["recipe"]["title"] == "西红柿蛋花汤"
    rid = recs[0]["recipe"]["id"]

    detail = execute_tool("get_recipe", {"recipe_id": rid}, current_user=me, session=session)
    assert detail["title"] == "西红柿蛋花汤"
    assert detail["steps"]
    assert "error" in execute_tool("get_recipe", {"recipe_id": 999999}, current_user=me, session=session)

    # 私有菜谱不能给别人看
    other = _user(session, "别人")
    private = Recipe(title="私房菜", ingredients=[{"name": "鸡蛋"}], steps=["一", "二", "三"],
                     owner_id=me.id, is_custom=True, source="ai")
    session.add(private)
    session.commit()
    session.refresh(private)
    assert "error" in execute_tool(
        "get_recipe", {"recipe_id": private.id}, current_user=other, session=session
    )


def test_shopping_and_reminder() -> None:
    session = _session()
    me = _user(session)
    other = _user(session, "别人")

    result = execute_tool(
        "add_shopping_items",
        {"items": [{"name": "牛肉", "quantity": "200", "unit": "g"}]},
        current_user=me, session=session,
    )
    assert result["count"] == 1
    assert session.exec(select(ShoppingItem)).one().user_id == me.id

    reminder = execute_tool(
        "create_reminder",
        {"text": "明天买牛肉", "remind_at": "2026-12-18T09:00:00+08:00"},
        current_user=me, session=session,
    )
    assert reminder["text"] == "明天买牛肉"
    assert session.exec(select(Reminder)).one().user_id == me.id

    bad = execute_tool(
        "create_reminder", {"text": "x", "remind_at": "不是时间"},
        current_user=me, session=session,
    )
    assert "error" in bad

    other_item = PantryItem(user_id=other.id, name="其他食材")
    session.add(other_item)
    session.commit()
    session.refresh(other_item)
    bad_ing = execute_tool(
        "create_reminder",
        {"text": "x", "remind_at": "2026-12-18T09:00:00Z", "ingredient_id": other_item.id},
        current_user=me, session=session,
    )
    assert "error" in bad_ing

    assert "error" in execute_tool("no_such_tool", {}, current_user=me, session=session)
