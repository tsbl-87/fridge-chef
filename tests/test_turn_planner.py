"""显式规划-验证层：计划识别、必需工具校验、缺工具一次重规划。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import anyio
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import User
from app.services import turn_planner
from app.services.agent import run_agent
from app.services.metrics import metrics
from data.seed import seed_recipes


def test_build_turn_plan_only_for_multi_step_meal_tasks() -> None:
    assert turn_planner.build_turn_plan("今天吃什么？") is None
    plan = turn_planner.build_turn_plan("帮我安排一周食谱，周三有饭局")
    assert plan is not None and plan.kind == "week_meal_plan"
    assert plan.required_tools == ("build_meal_plan",)
    prompt = plan.to_prompt()
    assert "显式计划" in prompt and "build_meal_plan" in prompt
    assert plan.missing_required(["get_fitness_profile"]) == ["build_meal_plan"]
    assert plan.missing_required(["build_meal_plan"]) == []

    generic = turn_planner.build_turn_plan("帮我规划一下明天的饮食安排")
    assert generic is not None and generic.kind == "meal_plan"
    assert "get_fitness_profile" in generic.required_tools

    next_week = turn_planner.build_turn_plan("帮我规划下周三餐")
    assert next_week is not None and next_week.kind == "week_meal_plan"
    assert "start=next_week" in next_week.to_prompt()


def test_verify_turn_reports_missing_tools_errors_and_empty() -> None:
    plan = turn_planner.build_turn_plan("帮我安排一周食谱")
    assert plan is not None
    bad = turn_planner.verify_turn(
        plan, tools_used=[], tool_errors=["build_meal_plan"], final_text=""
    )
    assert bad["ok"] is False and bad["missing_tools"] == ["build_meal_plan"]
    assert any("缺少必需工具" in item for item in bad["reasons"])
    assert any("工具调用有错误" in item for item in bad["reasons"])
    ok = turn_planner.verify_turn(
        plan, tools_used=["build_meal_plan"], tool_errors=[], final_text="一周计划..."
    )
    assert ok["ok"] is True and ok["reasons"] == []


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


@dataclass
class _ToolCall:
    id: str
    name: str
    arguments: str

    def __getattr__(self, name: str):  # pragma: no cover - 只兼容属性访问
        raise AttributeError(name)


class _LLM:
    model = "fake-planner"

    def __init__(self, streams: list[_Stream]) -> None:
        self.streams = list(streams)
        self.calls: list[list[dict[str, Any]]] = []
        self.tools: list[list[str]] = []

    def stream_chat(self, messages, tools=None):  # noqa: ANN001
        self.calls.append(messages)
        self.tools.append(
            [tool["function"]["name"] for tool in (tools or []) if "function" in tool]
        )
        return self.streams.pop(0)

    async def aclose(self) -> None:
        return None


def test_planner_replans_once_when_required_tool_missing(monkeypatch) -> None:
    plan = turn_planner.TurnPlan(
        kind="test_plan",
        goal="测试",
        required_tools=("get_fitness_profile",),
        steps=("调用 get_fitness_profile",),
        verification=("成功调用 get_fitness_profile",),
        replan_hint="请调用 get_fitness_profile。",
    )
    monkeypatch.setattr(turn_planner, "build_turn_plan", lambda message, user=None: plan)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(username="规划用户", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        llm = _LLM([
            _Stream(["先直接回答"]),
            _Stream(["查一下"], "tool_calls", [_ToolCall("c1", "get_fitness_profile", "{}")]),
            _Stream(["档案已读取。"]),
        ])
        before = metrics.snapshot().get("plans", {}).get("checks", 0)

        async def collect():
            return [
                event
                async for event in run_agent(
                    "规划测试", current_user=user, session=session, client=llm
                )
            ]

        events = asyncio.run(collect())
        assert len(llm.calls) == 3
        assert any("显式计划" in str(call[0]["content"]) for call in llm.calls)
        assert any("工作计划校验未通过" in str(m.get("content", "")) for m in llm.calls[1])
        assert events[-1]["type"] == "done" and events[-1]["finish_reason"] == "stop"
        assert "档案已读取" in "".join(e.get("text", "") for e in events)
        snapshot = metrics.snapshot()["plans"]
        assert snapshot["checks"] >= before + 1


def test_week_plan_is_pre_orchestrated_with_deterministic_reply() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        user = User(
            username="周计划用户",
            password_hash="x",
            sex="male",
            age=25,
            height_cm=175,
            weight_kg=70,
            activity_level="moderate",
            goal="maintain",
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        llm = _LLM([_Stream(["已按参考画像为你生成下周餐单，详情见下方卡片。"])])

        async def collect():
            return [
                event
                async for event in run_agent(
                    "帮我规划下周三餐",
                    current_user=user,
                    session=session,
                    client=llm,
                )
            ]

        events = anyio.run(collect)
        assert len(llm.calls) == 0
        assert [event["type"] for event in events] == ["tool_call", "text", "done"]
        assert events[0]["type"] == "tool_call"
        assert events[0]["name"] == "build_meal_plan"
        assert events[0]["arguments"] == {"scope": "week", "start": "next_week"}
        assert events[-1]["type"] == "done" and events[-1]["finish_reason"] == "stop"
        assert events[-1]["engine"] == "planner"
        artifact = events[-1]["meal_plan"]
        assert artifact is not None and artifact["scope"] == "week"
        assert len(artifact["days"]) == 7
        assert events[0]["result"]["planner"] == "variety_first_v1"
        reply = events[1]["text"]
        assert artifact["start_date"] in reply and artifact["end_date"] in reply
        assert "7 天餐单" in reply and "参考画像" not in reply
        assert "需要我按这份餐单整理采购清单吗？" in reply


def test_preferences_and_refresh_are_forwarded_in_pre_orchestration() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        user = User(
            username="换菜用户",
            password_hash="x",
            sex="male",
            age=25,
            height_cm=175,
            weight_kg=70,
            activity_level="moderate",
            goal="maintain",
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        llm = _LLM([_Stream(["已换一批更省钱、快手的下周餐单。"])])

        async def collect():
            return [
                event
                async for event in run_agent(
                    "帮我换一批菜，重新规划下周的三餐，要求更省钱、快手",
                    current_user=user,
                    session=session,
                    client=llm,
                )
            ]

        events = anyio.run(collect)
        assert len(llm.calls) == 0
        arguments = events[0]["arguments"]
        assert events[0]["name"] == "build_meal_plan"
        assert arguments["start"] == "next_week"
        assert arguments["preferences"] == ["budget", "quick"]
        assert isinstance(arguments.get("seed"), int) and arguments["seed"] > 0
        artifact = events[-1]["meal_plan"]
        assert artifact["applied_preferences"] == ["省钱平价", "快手省时"]
        assert len(artifact["days"]) == 7
        reply = events[1]["text"]
        assert "省钱平价" in reply and "快手省时" in reply
