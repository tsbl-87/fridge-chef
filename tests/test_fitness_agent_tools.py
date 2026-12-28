"""T-43 验收：智能体健身工具（记餐 / 今日进度 / 记体重 / 目标推荐）。"""

import copy

import anyio
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import MealLog, PantryItem, Recipe, User, WeightLog
from app.services.agent import fallback_chat, run_agent, system_prompt
from app.services.fitness import targets_for_user
from app.services.llm import ToolCall
from app.services.tools import TOOLS, execute_tool
from data.seed import seed_recipes


def _session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    seed_recipes(session)
    return session


def _user(session: Session, name: str = "龙", *, with_profile: bool = True) -> User:
    if with_profile:
        user = User(
            username=name,
            password_hash="x",
            sex="male",
            age=25,
            height_cm=175,
            weight_kg=70,
            activity_level="moderate",
            target_weight_kg=65,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        execute_tool(
            "set_fitness_goals",
            {"fitness_goals": ["lose_fat"], "primary_goal": "lose_fat"},
            current_user=user,
            session=session,
        )
        return user
    user = User(username=name, password_hash="x")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _tomato_egg(session: Session) -> Recipe:
    return session.exec(select(Recipe).where(Recipe.title == "番茄炒蛋")).one()


def test_fitness_tool_schemas_and_prompt() -> None:
    names = {tool["function"]["name"] for tool in TOOLS}
    assert {"get_fitness_profile", "log_meal", "get_health_report", "log_weight"} <= names
    assert "get_daily_progress" not in names
    recommend = next(tool for tool in TOOLS if tool["function"]["name"] == "recommend_recipes")
    goal = recommend["function"]["parameters"]["properties"]["goal"]
    assert "lose_fat" in goal["enum"] and "gain_muscle" in goal["enum"]
    prompt = system_prompt()
    for token in ("get_health_report", "log_meal", "log_weight", "get_fitness_profile"):
        assert token in prompt


def test_log_meal_and_daily_progress_tools() -> None:
    session = _session()
    user = _user(session)
    recipe = _tomato_egg(session)
    targets = targets_for_user(user)
    assert targets is not None

    result = execute_tool(
        "log_meal",
        {"recipe_id": recipe.id, "meal_type": "lunch", "servings": 1},
        current_user=user,
        session=session,
    )
    assert "error" not in result
    assert result["dish_name"] == "番茄炒蛋"
    assert result["calories_kcal"] == 260
    assert result["protein_g"] == 18
    assert result["progress"]["calories"]["consumed"] == 260.0
    assert result["progress"]["calories"]["target"] == targets["calorie_target_kcal"]
    assert result["progress"]["calories"]["remaining"] == round(
        targets["calorie_target_kcal"] - 260, 1
    )
    assert result["progress"]["protein_g"]["remaining"] == round(
        targets["protein_target_g"] - 18, 1
    )
    assert session.exec(select(MealLog)).one().user_id == user.id

    progress = execute_tool(
        "get_health_report", {"period": "day"}, current_user=user, session=session
    )
    assert progress["meal_count"] == 1
    assert progress["meals"][0]["dish_name"] == "番茄炒蛋"
    assert progress["calories"]["consumed"] == 260.0
    assert "target" in progress["calories"]

    manual = execute_tool(
        "log_meal",
        {
            "dish_name": "自制三明治", "meal_type": "snack",
            "calories_kcal": 400, "protein_g": 25,
        },
        current_user=user,
        session=session,
    )
    assert manual["calories_kcal"] == 400
    assert manual["protein_g"] == 25
    assert execute_tool(
        "get_health_report", {"period": "day", "date": "2026-12-16"},
        current_user=user, session=session,
    )["meal_count"] == 0

    assert "error" in execute_tool(
        "log_meal", {"dish_name": "没热量"}, current_user=user, session=session
    )
    assert "error" in execute_tool(
        "log_meal", {"recipe_id": 999999}, current_user=user, session=session
    )
    assert "error" in execute_tool(
        "log_meal", {"recipe_id": recipe.id, "meal_type": "brunch"},
        current_user=user, session=session,
    )
    assert "error" in execute_tool(
        "get_health_report", {"period": "day", "date": "2026/12/16"},
        current_user=user, session=session,
    )

    other = _user(session, "别人", with_profile=False)
    empty = execute_tool(
        "get_health_report", {"period": "day"}, current_user=other, session=session
    )
    assert empty["meal_count"] == 0
    assert empty["calories"]["target"] is None
    assert "message" in empty
    assert execute_tool(
        "get_health_report", {"period": "day", "date": "2026-12-16"},
        current_user=user, session=session,
    )["date"] == "2026-12-16"

    private = Recipe(
        title="私房菜", owner_id=user.id, is_custom=True,
        ingredients=[{"name": "鸡蛋"}], steps=["一", "二", "三"],
        calories_kcal=100, protein_g=5,
    )
    session.add(private)
    session.commit()
    session.refresh(private)
    denied = execute_tool(
        "log_meal", {"recipe_id": private.id}, current_user=other, session=session
    )
    assert "error" in denied


def test_log_weight_tool_trend_and_validation() -> None:
    session = _session()
    user = _user(session)
    assert execute_tool(
        "log_weight", {"weight_kg": 70}, current_user=user, session=session
    )["weight_kg"] == 70
    second = execute_tool(
        "log_weight", {"weight_kg": 68.5}, current_user=user, session=session
    )
    assert second["previous_weight_kg"] == 70
    assert second["change_kg"] == -1.5
    assert second["distance_to_target_kg"] == 3.5
    assert len(session.exec(select(WeightLog)).all()) == 2
    assert "error" in execute_tool(
        "log_weight", {"weight_kg": 301}, current_user=user, session=session
    )
    assert "error" in execute_tool(
        "log_weight", {"weight_kg": "不是数字"}, current_user=user, session=session
    )


def test_recommend_accepts_goal_argument() -> None:
    session = _session()
    user = _user(session)
    session.add_all([
        PantryItem(user_id=user.id, name="番茄"),
        PantryItem(user_id=user.id, name="鸡蛋"),
    ])
    session.commit()
    result = execute_tool(
        "recommend_recipes",
        {"goal": "lose_fat", "limit": 3},
        current_user=user,
        session=session,
    )
    assert "error" not in result
    assert result["count"] == 3
    assert all("goal_fit" in row for row in result["recommendations"])
    assert any(row["goal_fit"] == 1.0 for row in result["recommendations"])


class FakeStream:
    def __init__(self, texts=None, finish_reason="stop", tool_calls=None):
        self.texts = texts or []
        self.finish_reason = finish_reason
        self.tool_calls = tool_calls or []

    async def __aiter__(self):
        for text in self.texts:
            yield text


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def stream_chat(self, messages, tools=None, **options):
        self.calls.append(copy.deepcopy(messages))
        return self.responses.pop(0)


async def _collect(agen):
    return [event async for event in agen]


def test_agent_executes_new_fitness_tools() -> None:
    session = _session()
    user = _user(session)
    recipe = _tomato_egg(session)
    llm = FakeLLM([
        FakeStream([], "tool_calls", [
            ToolCall("c1", "log_meal", f'{{"recipe_id": {recipe.id}, "meal_type": "lunch"}}')
        ]),
        FakeStream([], "tool_calls", [ToolCall("c2", "get_health_report", '{"period": "day"}')]),
        FakeStream(["已经记上午餐，今天摄入 260 kcal。"]),
    ])

    events = anyio.run(
        lambda: _collect(run_agent("记一下午餐的番茄炒蛋", current_user=user, session=session, client=llm))
    )
    tool_events = [event for event in events if event["type"] == "tool_call"]
    assert [event["name"] for event in tool_events] == ["log_meal", "get_health_report"]
    assert tool_events[0]["result"]["calories_kcal"] == 260
    assert tool_events[1]["result"]["meal_count"] == 1
    assert events[-1]["finish_reason"] == "stop"
    assert session.exec(select(MealLog)).one().recipe_id == recipe.id
    assert len(llm.calls) == 3
    assert llm.calls[1][-1]["role"] == "tool"
    assert "番茄炒蛋" in llm.calls[1][-1]["content"]


def test_fallback_fitness_progress_meal_and_weight() -> None:
    session = _session()
    user = _user(session)
    logged = fallback_chat("记一下午餐的番茄炒蛋", current_user=user, session=session)
    assert logged["engine"] == "rule"
    assert "已记录午餐" in logged["text"]
    assert "260 kcal" in logged["text"]
    assert session.exec(select(MealLog)).one().meal_type == "lunch"

    progress = fallback_chat("今天还能吃多少", current_user=user, session=session)
    assert progress["engine"] == "rule"
    assert "260" in progress["text"]
    assert "剩余" in progress["text"]
    assert "126" in progress["text"]  # lose_fat protein target

    first = fallback_chat("帮我记一下体重 70 公斤", current_user=user, session=session)
    assert first["engine"] == "rule"
    assert "70 kg" in first["text"]
    second = fallback_chat("体重 68.5 公斤", current_user=user, session=session)
    assert "下降 1.5" in second["text"]
    assert "3.5" in second["text"]
    assert len(session.exec(select(WeightLog)).all()) == 2


def test_fallback_fitness_recommend_goal_and_missing_profile() -> None:
    session = _session()
    user = _user(session)
    answer = fallback_chat("我在减脂，鸡蛋和番茄能做什么", current_user=user, session=session)
    assert answer["engine"] == "rule"
    assert answer["recommendations"]
    assert "kcal" in answer["text"] and "蛋白" in answer["text"]

    no_profile = _user(session, "没档案", with_profile=False)
    blocked = fallback_chat("我在减脂，鸡蛋能做什么", current_user=no_profile, session=session)
    assert "健身档案" in blocked["text"]
    assert "算不出" in blocked["text"]
    assert blocked["recommendations"] == []

    progress = fallback_chat("今天还能吃多少", current_user=no_profile, session=session)
    assert "健身档案" in progress["text"]
    assert "不会编" in progress["text"]
