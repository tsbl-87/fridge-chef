"""T-19 验收：Agent 循环（≤3 轮）、工具结果回喂、坏参数、无 Key 兜底。"""

import copy

import anyio
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import User
from app.services import agent as agent_module
from app.services.agent import fallback_chat, run_agent
from app.services.llm import LLMNotConfigured, ToolCall
from data.seed import seed_recipes


class FakeStream:
    def __init__(self, texts=None, finish_reason="stop", tool_calls=None):
        self.texts = texts or []
        self.finish_reason = finish_reason
        self.tool_calls = tool_calls or []
        self._used = False

    async def __aiter__(self):
        for text in self.texts:
            yield text
        self._used = True


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[list[dict]] = []
        self.closed = False

    def stream_chat(self, messages, tools=None, **options):
        self.calls.append(copy.deepcopy(messages))
        return self.responses.pop(0)

    async def aclose(self):
        self.closed = True


class NoKeyLLM(FakeLLM):
    def stream_chat(self, messages, tools=None, **options):
        raise LLMNotConfigured("未配置 LLM_API_KEY")


def _ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    seed_recipes(session)
    user = User(username="龙", password_hash="x")
    session.add(user)
    session.commit()
    session.refresh(user)
    return session, user


async def _collect(agen):
    return [event async for event in agen]


def test_agent_tool_call_then_text() -> None:
    session, user = _ctx()
    llm = FakeLLM([
        FakeStream(["我先看你的档案。"], "tool_calls", [ToolCall("call_1", "get_fitness_profile", "{}")]),
        FakeStream(["你的方向是普通。"], "stop"),
    ])

    events = anyio.run(
        lambda: _collect(run_agent("今天吃什么？", current_user=user, session=session, client=llm))
    )
    types = [e["type"] for e in events]
    assert types == ["text", "tool_call", "text", "done"]
    assert events[1]["name"] == "get_fitness_profile"
    assert events[1]["result"]["direction"] == "healthy"
    assert events[-1]["finish_reason"] == "stop"
    assert len(llm.calls) == 2
    # 第 2 次调用前，messages 里已经有 assistant tool_calls + tool 结果
    roles = [m["role"] for m in llm.calls[1]]
    assert roles[:2] == ["system", "user"]
    assert "tool" in roles
    tool_msg = [m for m in llm.calls[1] if m["role"] == "tool"][0]
    assert "direction" in tool_msg["content"]


def test_agent_max_three_rounds() -> None:
    session, user = _ctx()
    llm = FakeLLM([
        FakeStream(["先查"], "tool_calls", [ToolCall("c1", "get_fitness_profile", "{}")]),
        FakeStream(["再查"], "tool_calls", [ToolCall("c2", "get_fitness_profile", "{}")]),
        FakeStream(["还查"], "tool_calls", [ToolCall("c3", "get_fitness_profile", "{}")]),
        FakeStream(["基于已有结果，最后整理给用户。"]),
    ])
    events = anyio.run(
        lambda: _collect(run_agent("x", current_user=user, session=session, client=llm))
    )
    assert len(llm.calls) == 4
    assert events[-1]["finish_reason"] == "max_tool_rounds"
    assert "最后整理给用户" in events[-2]["text"]
    assert llm.calls[-1][-1]["content"].startswith("【收尾指令】")


def test_agent_bad_tool_arguments_turn_into_error_and_continue() -> None:
    session, user = _ctx()
    llm = FakeLLM([
        FakeStream([], "tool_calls", [ToolCall("c1", "get_fitness_profile", "{bad json")]),
        FakeStream(["抱歉，我再试一次。"], "stop"),
    ])
    events = anyio.run(
        lambda: _collect(run_agent("x", current_user=user, session=session, client=llm))
    )
    tool_events = [e for e in events if e["type"] == "tool_call"]
    assert tool_events[0]["result"]["error"]
    assert len(llm.calls) == 2
    assert llm.calls[1][-1]["role"] == "tool"
    assert "error" in llm.calls[1][-1]["content"]


def test_agent_fallback_without_key() -> None:
    session, user = _ctx()
    llm = NoKeyLLM([])
    events = anyio.run(
        lambda: _collect(run_agent("今天吃什么", current_user=user, session=session, client=llm))
    )
    assert events[-1]["finish_reason"] == "fallback"
    assert events[-1]["engine"] == "rule"
    assert "本地规则" in "".join(e.get("text", "") for e in events)
    assert llm.closed is False  # 传入的 client 由调用方关


def test_fallback_chat_with_pantry() -> None:
    session, user = _ctx()
    result = fallback_chat("鸡蛋能做什么", current_user=user, session=session)
    assert result["engine"] == "rule"
    assert result["recommendations"]
    assert "本地规则" in result["text"]


def test_fallback_unknown_dish_searches_web_automatically(monkeypatch) -> None:
    session, user = _ctx()
    seen = {}

    def fake_search(query, max_results=5):
        seen["query"] = query
        return {
            "query": query, "engine": "fake", "fetched_at": "now", "count": 1,
            "results": [{
                "title": "红烧狮子头的家常做法",
                "url": "https://example.com/lion-head",
                "snippet": "五花肉剁馅，加马蹄和葱姜水，团成丸子炖 40 分钟。",
            }],
        }

    monkeypatch.setattr(agent_module.web_service, "search_web", fake_search)
    result = fallback_chat("红烧狮子头怎么做", current_user=user, session=session)
    assert result["engine"] == "web"
    assert "红烧狮子头" in seen["query"]
    assert "https://example.com/lion-head" in result["text"]
    assert "自动联网" in result["text"]


def test_fallback_nutrition_uses_public_food_database_before_web(monkeypatch) -> None:
    session, user = _ctx()

    def fake_food(query, max_results=5):
        assert "热量" in query
        return {
            "query": query,
            "engine": "usda_fdc",
            "source": "USDA FoodData Central",
            "count": 1,
            "results": [{
                "name": "Apples, raw, with skin",
                "url": "https://fdc.nal.usda.gov/food-details/175265/foods",
                "snippet": "每100g（USDA SR Legacy）：能量 52 kcal，蛋白质 0.26 g",
            }],
        }

    def no_web(*args, **kwargs):
        raise AssertionError("营养查询命中公开营养数据库时不应再搜网页")

    monkeypatch.setattr(agent_module.food_data_service, "search_food_data", fake_food)
    monkeypatch.setattr(agent_module.web_service, "search_web", no_web)
    result = fallback_chat("苹果的热量是多少", current_user=user, session=session)
    assert result["engine"] == "food_data"
    assert "USDA FoodData Central" in result["text"]
    assert "每100g" in result["text"]
    assert result["sources"] == [{
        "title": "Apples, raw, with skin",
        "url": "https://fdc.nal.usda.gov/food-details/175265/foods",
    }]


def test_fallback_nutrition_falls_back_to_web_when_food_database_fails(monkeypatch) -> None:
    session, user = _ctx()

    def food_fail(*args, **kwargs):
        raise agent_module.food_data_service.FoodDataError("营养数据库暂不可用")

    def fake_web(query, max_results=5):
        return {
            "query": query, "engine": "fake", "fetched_at": "now", "count": 1,
            "results": [{"title": "热量资料", "url": "https://example.com/calories", "snippet": "摘要"}],
        }

    monkeypatch.setattr(agent_module.food_data_service, "search_food_data", food_fail)
    monkeypatch.setattr(agent_module.web_service, "search_web", fake_web)
    result = fallback_chat("苹果的热量是多少", current_user=user, session=session)
    assert result["engine"] == "web"
    assert "https://example.com/calories" in result["text"]


def test_fallback_local_dish_does_not_search_web(monkeypatch) -> None:
    session, user = _ctx()

    def should_not_call(*args, **kwargs):
        raise AssertionError("本地已有这道菜，不应该联网")

    monkeypatch.setattr(agent_module.web_service, "search_web", should_not_call)
    result = fallback_chat("番茄炒蛋怎么做", current_user=user, session=session)
    assert result["engine"] == "rule"
    assert "番茄炒蛋" in result["text"]
    assert "步骤" in result["text"]
    assert "鸡蛋打散" in result["text"]


def test_agent_fallback_web_engine_event(monkeypatch) -> None:
    session, user = _ctx()
    monkeypatch.setattr(
        agent_module.web_service, "search_web",
        lambda query, max_results=5: {
            "query": query, "engine": "fake", "fetched_at": "now", "count": 1,
            "results": [{"title": "结果", "url": "https://example.com/x", "snippet": "摘要"}],
        },
    )
    llm = NoKeyLLM([])
    events = anyio.run(
        lambda: _collect(run_agent("红烧狮子头怎么做", current_user=user, session=session, client=llm))
    )
    assert events[-1]["finish_reason"] == "fallback"
    assert events[-1]["engine"] == "web"
    assert "https://example.com/x" in "".join(e.get("text", "") for e in events)


def test_fallback_exercise_from_message_goal() -> None:
    session, user = _ctx()
    result = fallback_chat("我在增肌，今天练什么？", current_user=user, session=session)
    assert result["engine"] == "rule"
    assert "增肌" in result["text"]
    assert "组 ×" in result["text"]
    assert "运动建议仅供参考" in result["text"]
    assert result["recommendations"] == []


def test_fallback_exercise_without_goal_asks_for_goal() -> None:
    session, user = _ctx()
    result = fallback_chat("今天练什么？", current_user=user, session=session)
    assert "增肌" in result["text"] and "减脂" in result["text"]
    assert "组 ×" not in result["text"]


def test_fallback_daily_fitness_advice() -> None:
    session, user = _ctx()
    result = fallback_chat("给我今天的健身建议，我在增肌", current_user=user, session=session)
    assert result["engine"] == "rule"
    assert "今日健身建议" in result["text"]
    assert "训练：" in result["text"]
    assert "营养：" in result["text"]
    assert "恢复：" in result["text"]
    assert "仅供参考" in result["text"]


def test_fallback_fitness_goals_multi_select_and_healthy_direction() -> None:
    session, user = _ctx()
    user.sex = "male"
    user.age = 25
    user.height_cm = 175
    user.weight_kg = 70
    user.activity_level = "moderate"
    session.add(user)
    session.commit()
    session.refresh(user)

    prompt = fallback_chat("我要选择健身目标", current_user=user, session=session)
    assert prompt["engine"] == "rule"
    assert "可以多选" in prompt["text"]
    assert "普通" in prompt["text"]
    assert user.fitness_goals == []

    chosen = fallback_chat("增肌、塑形，主目标增肌", current_user=user, session=session)
    assert "已保存健身目标" in chosen["text"]
    assert "增肌" in chosen["text"] and "塑形" in chosen["text"]
    assert user.fitness_goals == ["gain_muscle", "body_recomp"]
    assert user.goal == "gain_muscle"
    assert user.daily_calorie_target == 2844
    assert "2844" in chosen["text"]

    healthy = fallback_chat("健康饮食", current_user=user, session=session)
    assert "普通" in healthy["text"]
    assert user.fitness_goals == []
    assert user.goal == "maintain"
    assert user.daily_calorie_target == 2594


def test_fallback_medical_health_mode() -> None:
    session, user = _ctx()
    user.sex = "male"
    user.age = 25
    user.height_cm = 175
    user.weight_kg = 70
    user.activity_level = "moderate"
    session.add(user)
    session.commit()
    session.refresh(user)

    prompt = fallback_chat("我要选择健身目标", current_user=user, session=session)
    assert "医疗健康" in prompt["text"]
    assert "不能替代医生" in prompt["text"]

    result = fallback_chat("我要切换到医疗健康模式", current_user=user, session=session)
    assert "医疗健康" in result["text"]
    assert "不能替代医生" in result["text"]
    assert user.profile_direction == "medical"
    assert user.fitness_goals == []
    assert user.goal == "maintain"
    assert user.daily_calorie_target == 2594

    back = fallback_chat("增肌、塑形，主目标增肌", current_user=user, session=session)
    assert "已保存健身目标" in back["text"]
    assert user.profile_direction == "fitness"
    assert user.fitness_goals == ["gain_muscle", "body_recomp"]

def test_fitness_mode_without_goal_appends_followup_only_at_end() -> None:
    from app.services import fitness as fitness_service

    session, user = _ctx()
    fitness_service.apply_profile_direction(user, "fitness")
    session.add(user)
    session.commit()
    session.refresh(user)
    assert user.fitness_goals == [] and fitness_service.profile_direction(user) == "fitness"
    llm = FakeLLM([FakeStream(texts=["番茄炒蛋是不错的选择。"])])
    events = anyio.run(
        lambda: _collect(run_agent("今天吃什么？", current_user=user, session=session, client=llm))
    )
    texts = [event["text"] for event in events if event["type"] == "text"]
    assert texts[0] == "番茄炒蛋是不错的选择。"
    assert texts[-1].strip() == agent_module.FITNESS_GOAL_FOLLOWUP
    assert "健身模式" in texts[-1]

    user.fitness_goals = ["lose_fat"]
    user.goal = "lose_fat"
    session.add(user)
    session.commit()
    llm2 = FakeLLM([FakeStream(texts=["好的。"])])
    events2 = anyio.run(
        lambda: _collect(run_agent("今天吃什么？", current_user=user, session=session, client=llm2))
    )
    assert all(agent_module.FITNESS_GOAL_FOLLOWUP not in e.get("text", "") for e in events2)
