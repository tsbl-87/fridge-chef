"""菜谱库为空时的常见菜推荐、忌口询问与档案写入。"""

from __future__ import annotations

import asyncio
from collections.abc import Generator

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import User
from app.services.common_dishes import needs_diet_question, recommend_common_dishes
from app.services.diet_profile import apply_diet_mentions, detect_diet_mentions
from app.services.local_chat import local_chat_answer


@pytest.fixture()
def session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def _user(session: Session, **fields) -> User:
    user = User(username="常见菜测试", password_hash="x", **fields)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_empty_library_still_gives_concrete_dish_names(session) -> None:
    user = _user(session)
    result = local_chat_answer(
        "今天吃什么？推荐 3 道菜", current_user=user, session=session, local_only=True
    )
    assert result["handled"] is True
    text = result["text"]
    assert "你的菜谱库还没有菜" in text
    dish_lines = [line for line in text.splitlines() if line[:2] in {"1.", "2.", "3."}]
    assert len(dish_lines) == 3
    assert all("kcal" in line for line in dish_lines)
    # 普通对话不再用健身式的「一拳 / 一掌心」说法。
    assert "一拳" not in text and "掌心" not in text
    # 档案没有忌口和过敏时，主动问一次。
    assert "忌口" in text and "过敏" in text


def test_recommendations_respect_allergens_and_restrictions(session) -> None:
    user = _user(session, allergens=["鸡蛋"], dietary_restrictions=["虾"])
    dishes = recommend_common_dishes(user, limit=5)
    assert dishes
    titles = [dish["title"] for dish in dishes]
    assert not any("蛋" in title for title in titles)
    assert not any("虾" in title for title in titles)
    assert needs_diet_question(user) is False


def test_diet_mentions_are_detected_and_written_to_profile(session) -> None:
    assert detect_diet_mentions("我对虾过敏，也不吃香菜") == (["虾"], ["香菜"])
    assert detect_diet_mentions("我不吃晚饭") == ([], [])
    assert detect_diet_mentions("今天想吃得清淡一点") == ([], [])
    assert detect_diet_mentions("我不吃花生，对坚果和芒果过敏") == (
        ["坚果", "芒果", "花生"],
        [],
    )
    assert detect_diet_mentions("海鲜过敏") == (["海鲜"], [])

    user = _user(session)
    notice = apply_diet_mentions(session, user, "我对花生过敏，另外不吃香菜")
    assert "花生" in notice and "香菜" in notice
    saved = session.get(User, user.id)
    assert saved is not None
    assert saved.allergens == ["花生"]
    assert saved.dietary_restrictions == ["香菜"]
    # 同一条信息重复说不会重复写。
    assert apply_diet_mentions(session, user, "我对花生过敏") == ""


def test_run_agent_announces_diet_update_before_answer(session, monkeypatch) -> None:
    from app.config import settings
    from app.services.agent import run_agent

    monkeypatch.setattr(settings, "chat_local_only", True)
    monkeypatch.setattr(settings, "chat_fast_path", True)
    user = _user(session)

    async def collect() -> list[dict]:
        return [
            event
            async for event in run_agent(
                "我不吃香菜", current_user=user, session=session
            )
        ]

    events = asyncio.run(collect())
    assert events[0]["type"] == "text"
    assert "记下了" in events[0]["text"]
    assert events[-1]["type"] == "done"
    saved = session.get(User, user.id)
    assert saved is not None
    assert "香菜" in (saved.dietary_restrictions or [])


def test_few_library_recipes_are_topped_up_with_common_dishes(session) -> None:
    from app.models import Recipe
    from app.services.agent import fallback_chat

    user = _user(session)
    session.add(Recipe(
        title="番茄炒蛋",
        ingredients=[{"name": "番茄", "amount": "1", "unit": "个"}],
        time_minutes=10,
        calories_kcal=200,
        protein_g=10,
        owner_id=user.id,
        is_custom=True,
        source="ai",
    ))
    session.commit()

    result = fallback_chat(
        "推荐几道家常菜", current_user=user, session=session,
        allow_web=False, local_only=True,
    )
    assert "番茄炒蛋" in result["text"]
    assert "再从常见做法里补几道" in result["text"]
    assert result["recommendations"] and result["recommendations"][0]["title"] == "番茄炒蛋"


def test_incomplete_profile_falls_back_to_normal_adult_guidance(session) -> None:
    user = _user(session)
    result = local_chat_answer(
        "帮我安排今天的三餐", current_user=user, session=session, local_only=True
    )
    text = result["text"]
    assert result["intent"] == "meal_plan_reference"
    assert "普通成年人" in text
    assert "再生成餐单" not in text
    assert [line for line in text.splitlines() if line[:2] in {"1.", "2.", "3."}]


def test_update_diet_profile_tool_writes_and_dedupes(session) -> None:
    from app.services.tools import execute_tool

    user = _user(session)
    first = execute_tool(
        "update_diet_profile",
        {"allergens": ["虾"], "dietary_restrictions": ["香菜"]},
        current_user=user,
        session=session,
    )
    assert first["ok"] is True
    assert first["added_allergens"] == ["虾"]
    assert first["added_restrictions"] == ["香菜"]
    assert "避开" in first["message"]

    again = execute_tool(
        "update_diet_profile",
        {"allergens": ["虾"]},
        current_user=user,
        session=session,
    )
    assert again["added_allergens"] == []
    assert "没有重复添加" in again["message"]

    empty = execute_tool("update_diet_profile", {}, current_user=user, session=session)
    assert "error" in empty


def test_common_dishes_prefer_favorite_taste_then_popularity(session) -> None:
    user = _user(session)
    dishes = recommend_common_dishes(user, limit=3)
    assert len(dishes) == 3
    # 一点偏好都没有时先给大众菜，但一轮里要有蛋白、有蔬菜。
    assert any(float(dish["protein_g"]) >= 12 for dish in dishes)
    veg_text = " ".join(" ".join(dish.get("ingredients") or []) for dish in dishes)
    assert any(word in veg_text for word in ("番茄", "西兰花", "菠菜", "豆腐", "黄瓜", "木耳"))

    profile = {
        "favorite_count": 1,
        "top_flavors": ["清淡"],
        "top_ingredients": ["西兰花"],
        "top_methods": ["炒"],
    }
    liked = recommend_common_dishes(user, limit=3, profile=profile)
    assert any("西兰花" in dish["title"] for dish in liked)
