"""Agent 最终回答的追问兜底：模型漏问时补一句，已问过时不重复。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import anyio
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import User
from app.services.agent import run_agent
from app.services.llm import ToolCall


@dataclass
class _Stream:
    deltas: list[str]
    finish_reason: str = "stop"
    tool_calls: list[Any] = field(default_factory=list)
    usage: dict[str, Any] | None = None

    def __aiter__(self):
        async def gen():
            for item in self.deltas:
                yield item

        return gen()


class _LLM:
    model = "fake-followup"

    def __init__(self, streams: list[_Stream]) -> None:
        self.streams = list(streams)

    def stream_chat(self, messages, tools=None):  # noqa: ANN001
        return self.streams.pop(0)

    async def aclose(self) -> None:
        return None


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    user = User(username="追问测试", password_hash="x")
    session.add(user)
    session.commit()
    session.refresh(user)
    return session


async def _collect(agen):
    return [event async for event in agen]


def test_agent_appends_tool_followup_when_model_omits_question() -> None:
    with _session() as session:
        user = session.exec(select(User)).one()
        llm = _LLM([
            _Stream(
                [],
                "tool_calls",
                [ToolCall("c1", "log_meal", json.dumps(
                    {"dish_name": "测试午餐", "calories_kcal": 300, "meal_type": "lunch"},
                    ensure_ascii=False,
                ))],
            ),
            _Stream(["已经记好午餐。"]),
        ])

        events = anyio.run(
            lambda: _collect(
                run_agent(
                    "记一下午餐的测试午餐",
                    current_user=user,
                    session=session,
                    client=llm,
                )
            )
        )
        text_events = [event["text"] for event in events if event["type"] == "text"]
        assert text_events[0] == "已经记好午餐。"
        assert text_events[-1].strip() == "要不要我看看你今天还差多少热量和蛋白质？"
        assert sum("？" in text for text in text_events) == 1


def test_agent_does_not_repeat_question_already_asked_by_model() -> None:
    with _session() as session:
        user = session.exec(select(User)).one()
        llm = _LLM([
            _Stream(
                [],
                "tool_calls",
                [ToolCall("c1", "log_meal", json.dumps(
                    {"dish_name": "测试午餐", "calories_kcal": 300, "meal_type": "lunch"},
                    ensure_ascii=False,
                ))],
            ),
            _Stream(["已经记好午餐，要不要我看看你今天的剩余额度？"]),
        ])

        events = anyio.run(
            lambda: _collect(
                run_agent(
                    "记一下午餐的测试午餐",
                    current_user=user,
                    session=session,
                    client=llm,
                )
            )
        )
        text_events = [event["text"] for event in events if event["type"] == "text"]
        assert text_events == ["已经记好午餐，要不要我看看你今天的剩余额度？"]


def test_agent_does_not_add_a_generic_question_without_a_tool_extension() -> None:
    with _session() as session:
        user = session.exec(select(User)).one()
        llm = _LLM([_Stream(["番茄炒蛋是不错的选择。"])])

        events = anyio.run(
            lambda: _collect(
                run_agent(
                    "今天吃什么？",
                    current_user=user,
                    session=session,
                    client=llm,
                )
            )
        )
        text_events = [event["text"] for event in events if event["type"] == "text"]
        assert text_events == ["番茄炒蛋是不错的选择。"]
