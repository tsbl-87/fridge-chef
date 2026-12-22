"""T-19 验收：7 个基础工具、用户隔离、参数校验。"""

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import PantryItem, Recipe, Reminder, ShoppingItem, User
from app.services.tools import (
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
        "get_pantry", "add_pantry_items", "remove_pantry_item",
        "recommend_recipes", "get_recipe", "add_shopping_items", "create_reminder",
    "search_food_data", "web_search", "fetch_webpage", "recommend_exercises", "get_daily_fitness_advice",
        "get_fitness_profile", "log_meal", "get_daily_progress", "log_weight",
        "set_fitness_scene", "set_fitness_goals", "set_health_mode",
        "generate_recipe", "save_custom_recipe", "list_my_recipes",
        "query_nutrition", "get_monthly_report", "get_weekly_report",
        "set_chronic_tags", "get_health_rules", "get_risk_review", "get_day_targets",
        "log_exercise", "replace_recipe_ingredient", "build_meal_plan",
        "remember_user_fact", "forget_user_memory",
    }
    assert all(t["function"]["parameters"]["type"] == "object" for t in TOOLS)
    assert all("user_id" not in t["function"]["parameters"]["properties"] for t in TOOLS)


def test_pantry_tools_and_isolation() -> None:
    session = _session()
    me = _user(session, "龙")
    other = _user(session, "别人")
    session.add(PantryItem(user_id=other.id, name="牛奶"))
    session.commit()

    assert execute_tool("get_pantry", {}, current_user=me, session=session) == []
    result = execute_tool(
        "add_pantry_items",
        {"items": [{"name": "鸡蛋", "quantity": 3, "unit": "个"}, {"name": "番茄"}]},
        current_user=me, session=session,
    )
    assert result["count"] == 2
    names = [i["name"] for i in execute_tool("get_pantry", {}, current_user=me, session=session)]
    assert names == ["番茄", "鸡蛋"] or set(names) == {"鸡蛋", "番茄"}

    # 不能删别人的数据
    err = execute_tool("remove_pantry_item", {"name": "牛奶"}, current_user=me, session=session)
    assert "error" in err
    assert execute_tool("get_pantry", {}, current_user=other, session=session)[0]["name"] == "牛奶"

    ok = execute_tool("remove_pantry_item", {"name": "鸡蛋"}, current_user=me, session=session)
    assert ok["removed"] == "鸡蛋"
    assert execute_tool("remove_pantry_item", {"name": "不存在"}, current_user=me, session=session)["error"]

    bad = execute_tool("add_pantry_items", {"items": [{"name": "   "}]}, current_user=me, session=session)
    assert "error" in bad
    # 模型想塞 user_id 也不行（函数不接受）
    spoof = execute_tool(
        "add_pantry_items", {"items": [{"name": "土豆"}], "user_id": other.id},
        current_user=me, session=session,
    )
    assert "error" in spoof


def test_recommend_and_get_recipe() -> None:
    session = _session()
    me = _user(session)
    execute_tool(
        "add_pantry_items",
        {"items": [{"name": "番茄"}, {"name": "鸡蛋"}]},
        current_user=me, session=session,
    )
    result = execute_tool("recommend_recipes", {"limit": 3}, current_user=me, session=session)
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
