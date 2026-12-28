"""聊天链路对豆包 Pro 的响应速度选项。"""

from __future__ import annotations

from typing import Any

import anyio
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import User
from app.services.agent import run_agent
from app.services.llm import chat_stream_options


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("doubao-seed-2-1-pro-260915", {"reasoning_effort": "minimal"}),
        ("Doubao-pro", {"reasoning_effort": "minimal"}),
        ("deepseek-chat", {}),
        ("", {}),
        (None, {}),
    ],
)
def test_chat_stream_options_only_changes_doubao(model: str | None, expected: dict[str, str]) -> None:
    assert chat_stream_options(model) == expected


class _Stream:
    finish_reason = "stop"
    tool_calls: list[Any] = []
    usage = None

    async def __aiter__(self):
        yield "好的。"


class _LLM:
    model = "doubao-seed-2-1-pro-260915"

    def __init__(self) -> None:
        self.options: list[dict[str, Any]] = []

    def stream_chat(self, messages, tools=None, **options):  # noqa: ANN001
        self.options.append(options)
        return _Stream()

    async def aclose(self) -> None:
        return None


def test_agent_passes_minimal_reasoning_to_doubao_chat() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="速度测试", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        llm = _LLM()

        async def collect():
            return [
                event
                async for event in run_agent(
                    "你好",
                    current_user=user,
                    session=session,
                    client=llm,
                )
            ]

        events = anyio.run(collect)
        assert events[-1]["type"] == "done"
        assert llm.options == [{"reasoning_effort": "minimal"}]
