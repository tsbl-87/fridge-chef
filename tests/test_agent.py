"""T-19 验收：Agent 循环（≤3 轮）、工具结果回喂、坏参数、无 Key 兜底。"""

import copy

import anyio
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import PantryItem, User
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
    session.add(PantryItem(user_id=user.id, name="鸡蛋"))
    session.commit()
    return session, user


async def _collect(agen):
    return [event async for event in agen]


def test_agent_tool_call_then_text() -> None:
    session, user = _ctx()
    llm = FakeLLM([
        FakeStream(["我先看看冰箱。"], "tool_calls", [ToolCall("call_1", "get_pantry", "{}")]),
        FakeStream(["有鸡蛋，可以做番茄炒蛋。"], "stop"),
    ])

    events = anyio.run(
        lambda: _collect(run_agent("今天吃什么？", current_user=user, session=session, client=llm))
    )
    types = [e["type"] for e in events]
    assert types == ["text", "tool_call", "text", "done"]
    assert events[1]["name"] == "get_pantry"
    assert events[1]["result"][0]["name"] == "鸡蛋"
    assert events[-1]["finish_reason"] == "stop"
    assert len(llm.calls) == 2
    # 第 2 次调用前，messages 里已经有 assistant tool_calls + tool 结果
    roles = [m["role"] for m in llm.calls[1]]
    assert roles[:2] == ["system", "user"]
    assert "tool" in roles
    tool_msg = [m for m in llm.calls[1] if m["role"] == "tool"][0]
    assert "鸡蛋" in tool_msg["content"]


def test_agent_max_three_rounds() -> None:
    session, user = _ctx()
    llm = FakeLLM([
        FakeStream(["先查"], "tool_calls", [ToolCall("c1", "get_pantry", "{}")]),
        FakeStream(["再查"], "tool_calls", [ToolCall("c2", "get_pantry", "{}")]),
        FakeStream(["还查"], "tool_calls", [ToolCall("c3", "get_pantry", "{}")]),
    ])
    events = anyio.run(
        lambda: _collect(run_agent("x", current_user=user, session=session, client=llm))
    )
    assert len(llm.calls) == 3
    assert events[-1]["finish_reason"] == "max_tool_rounds"
    assert "3 轮" in events[-2]["text"]


def test_agent_bad_tool_arguments_turn_into_error_and_continue() -> None:
    session, user = _ctx()
    llm = FakeLLM([
        FakeStream([], "tool_calls", [ToolCall("c1", "get_pantry", "{bad json")]),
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
