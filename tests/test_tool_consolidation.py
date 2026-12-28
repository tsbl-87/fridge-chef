"""聊天工具合并：只暴露合并后的工具，旧能力降为私有实现。"""

from __future__ import annotations

import pytest

from app.models import User
from app.services import tools as tools_module
from app.services.tools import ToolError


def _user() -> User:
    return User(username="合并工具", password_hash="x")


def test_health_report_dispatches_by_period(monkeypatch) -> None:
    user = _user()
    monkeypatch.setattr(tools_module, "_get_daily_progress", lambda **kwargs: {"kind": "day", **kwargs})
    monkeypatch.setattr(tools_module, "_get_weekly_report", lambda **kwargs: {"kind": "week", **kwargs})
    monkeypatch.setattr(tools_module, "_get_monthly_report", lambda **kwargs: {"kind": "month", **kwargs})
    assert tools_module.get_health_report(
        current_user=user, session=None, period="day", date="2026-12-27"
    ) == {"kind": "day", "current_user": user, "session": None, "date": "2026-12-27", "period": "day"}
    assert tools_module.get_health_report(
        current_user=user, session=None, period="week", date="2026-12-27"
    )["kind"] == "week"
    assert tools_module.get_health_report(
        current_user=user, session=None, period="month", month="2026-12"
    )["kind"] == "month"
    with pytest.raises(ToolError):
        tools_module.get_health_report(current_user=user, session=None, period="year")


def test_lookup_nutrition_uses_local_then_usda(monkeypatch) -> None:
    user = _user()
    usda_calls: list[tuple[str, int]] = []
    monkeypatch.setattr(
        tools_module,
        "_query_nutrition",
        lambda **kwargs: {"found": True, "weight_g": kwargs["weight_g"]},
    )
    local = tools_module.lookup_nutrition(
        current_user=user, session=None, query="鸡胸肉", weight_g=150
    )
    assert local["source"] == "local" and local["found"] is True
    assert usda_calls == []

    monkeypatch.setattr(
        tools_module,
        "_query_nutrition",
        lambda **kwargs: {"found": False},
    )
    monkeypatch.setattr(
        tools_module.food_data_service,
        "search_food_data",
        lambda query, max_results: usda_calls.append((query, max_results)) or {
            "results": [{"name": "chicken breast"}]
        },
    )
    remote = tools_module.lookup_nutrition(
        current_user=user, session=None, query="鸡胸肉", max_results=3
    )
    assert remote["source"] == "usda_fdc" and remote["local_found"] is False
    assert usda_calls == [("鸡胸肉", 3)]


def test_web_lookup_switches_between_search_and_page(monkeypatch) -> None:
    monkeypatch.setattr(
        tools_module.web_service,
        "search_web",
        lambda query, max_results=5: {"query": query, "results": []},
    )
    monkeypatch.setattr(
        tools_module.web_service,
        "fetch_webpage",
        lambda url: {"url": url, "text": "正文"},
    )
    search = tools_module.web_lookup(query="番茄炒蛋", current_user=None, session=None)
    page = tools_module.web_lookup(url="https://example.com/a", current_user=None, session=None)
    assert search["mode"] == "search"
    assert page["mode"] == "page" and page["text"] == "正文"
    with pytest.raises(ToolError):
        tools_module.web_lookup(current_user=None, session=None)


def test_fitness_health_and_memory_actions(monkeypatch) -> None:
    user = _user()
    user.profile_direction = "medical"
    monkeypatch.setattr(
        tools_module,
        "_recommend_exercises",
        lambda **kwargs: {"kind": "exercises", **kwargs},
    )
    monkeypatch.setattr(
        tools_module,
        "_get_daily_fitness_advice",
        lambda **kwargs: {"kind": "daily", **kwargs},
    )
    assert tools_module.get_fitness_advice(
        current_user=user, session=None, mode="exercises", limit=4
    )["kind"] == "exercises"
    assert tools_module.get_fitness_advice(
        current_user=user, session=None, mode="daily", date="2026-12-27"
    )["kind"] == "daily"

    monkeypatch.setattr(tools_module, "_get_health_rules", lambda **kwargs: {"kind": "rules"})
    monkeypatch.setattr(tools_module, "_get_risk_review", lambda **kwargs: {"kind": "risk", **kwargs})
    monkeypatch.setattr(
        tools_module,
        "_set_chronic_tags",
        lambda **kwargs: {"kind": "set_tags", **kwargs},
    )
    assert tools_module.health_rules(
        current_user=user, session=None, action="rules"
    ) == {"kind": "rules"}
    assert tools_module.health_rules(
        current_user=user, session=None, action="risk", date="2026-12-27"
    )["kind"] == "risk"
    tagged = tools_module.health_rules(
        current_user=user, session=None, action="set_tags", tags=["hypertension"]
    )
    assert tagged["kind"] == "set_tags" and tagged["tags"] == ["hypertension"]

    monkeypatch.setattr(
        tools_module,
        "_remember_user_fact",
        lambda **kwargs: {"action": "remember", **kwargs},
    )
    monkeypatch.setattr(
        tools_module,
        "_forget_user_memory",
        lambda **kwargs: {"action": "forget", **kwargs},
    )
    remembered = tools_module.manage_memory(
        current_user=user, session=None, action="remember", fact="不吃香菜"
    )
    assert remembered["action"] == "remember" and remembered["fact"] == "不吃香菜"
    assert tools_module.manage_memory(
        current_user=user, session=None, action="forget", memory_id=7
    )["action"] == "forget"
    with pytest.raises(ToolError):
        tools_module.manage_memory(current_user=user, session=None, action="remember")
