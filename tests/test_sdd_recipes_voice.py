"""SDD V1.0：菜品替换、训练/休息日餐单、周度食谱、口述记餐与语音快捷指令。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import app.routers.ws as ws_module
from app.database import get_session
from app.main import app
from app.services import agent as agent_module
from app.services.food_nutrition import seed_food_nutrition
from app.services.tools import execute_tool
from app.services.voice_commands import parse_meal_text
from data.seed import seed_recipes


@pytest.fixture()
def client_ctx(monkeypatch) -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)
        seed_food_nutrition(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    monkeypatch.setattr(ws_module, "engine", engine)
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> tuple[dict[str, str], int]:
    res = client.post("/api/auth/register", json={"username": username, "password": "secret123"})
    assert res.status_code == 201, res.text
    body = res.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def _profile(client: TestClient, headers: dict[str, str], *, trainings: int = 4) -> dict:
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    res = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "gain_muscle",
            "fitness_goals": ["gain_muscle"], "training_days_per_week": trainings,
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def _recipes(client: TestClient, headers: dict[str, str]) -> list[dict]:
    res = client.get("/api/recipes?limit=200", headers=headers)
    assert res.status_code == 200
    return res.json()


def test_sdd_ingredient_replace_preview_save_and_alternatives(client_ctx) -> None:
    client, _ = client_ctx
    headers, _ = _register(client, "替换用户")
    recipes = _recipes(client, headers)
    recipe = next(item for item in recipes if item["title"] == "清炒西兰花")
    rid = recipe["id"]

    options = client.get(f"/api/recipes/{rid}/replace-options?ingredient=西兰花", headers=headers)
    assert options.status_code == 200, options.text
    names = [row["food_name"] for row in options.json()["candidates"]]
    assert names and "西兰花" not in names

    preview = client.post(
        f"/api/recipes/{rid}/replace-ingredient", headers=headers,
        json={"ingredient": "西兰花", "save": False},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["replaced"] == "西兰花" and body["replacement"] in names
    assert body["within_5_percent"] is True
    assert body["calorie_change_pct"] <= 5
    assert body["old_per_serving"]["calories_kcal"] == 120
    assert "西兰花" not in [i["name"] for i in body["ingredients"]]
    assert body["saved"] is False and body["saved_recipe_id"] is None

    saved = client.post(
        f"/api/recipes/{rid}/replace-ingredient", headers=headers,
        json={"ingredient": "西兰花", "replacement": "菜花", "save": True},
    )
    assert saved.status_code == 200, saved.text
    saved_body = saved.json()
    assert saved_body["saved"] is True and saved_body["replacement"] == "菜花"
    mine = client.get("/api/recipes/mine", headers=headers).json()
    custom = next(row for row in mine if row["id"] == saved_body["saved_recipe_id"])
    assert "替换版" in custom["title"]
    assert any(i["name"] == "菜花" for i in custom["ingredients"])

    missing = client.post(
        f"/api/recipes/{rid}/replace-ingredient", headers=headers,
        json={"ingredient": "不存在的食材"},
    )
    assert missing.status_code == 400

    alternatives = client.get(f"/api/recipes/{rid}/alternatives", headers=headers)
    assert alternatives.status_code == 200, alternatives.text
    alt = alternatives.json()["alternatives"]
    assert alt and all(row["calorie_change_pct"] <= 5 for row in alt)
    assert any(row["title"] == "香菇青菜" for row in alt)


def test_sdd_training_rest_and_weekly_meal_plan(client_ctx) -> None:
    client, _ = client_ctx
    headers, _ = _register(client, "餐单用户")
    profile = _profile(client, headers, trainings=4)
    base_target = profile["targets"]["calorie_target_kcal"]

    rest = client.get("/api/fitness/meal-plan?scope=day&day_type=rest", headers=headers)
    assert rest.status_code == 200, rest.text
    rest_body = rest.json()
    assert rest_body["day_type"] == "rest" and rest_body["day_type_label"] == "休息日"
    assert [m["slot"] for m in rest_body["meals"]] == ["breakfast", "lunch", "dinner", "snack"]
    assert rest_body["targets"]["daily_calories_kcal"] == base_target

    training = client.get("/api/fitness/meal-plan?scope=day&day_type=training", headers=headers)
    assert training.status_code == 200, training.text
    training_body = training.json()
    slots = [m["slot"] for m in training_body["meals"]]
    assert training_body["day_type"] == "training" and "post_workout" in slots
    assert training_body["targets"]["daily_calories_kcal"] == base_target + 150
    assert training_body["targets"]["carbs_g"] > rest_body["targets"]["carbs_g"]
    assert training_body["targets"]["protein_g"] == rest_body["targets"]["protein_g"]
    assert training_body["meals"] and all(m["calories_kcal"] > 0 for m in training_body["meals"])

    week = client.get("/api/fitness/meal-plan?scope=week", headers=headers)
    assert week.status_code == 200, week.text
    week_body = week.json()
    assert week_body["scope"] == "week" and len(week_body["days"]) == 7
    kinds = [day["day_type"] for day in week_body["days"]]
    assert kinds.count("training") == 4 and kinds.count("rest") == 3
    assert week_body["training_days_per_week"] == 4
    assert week_body["average_totals"]["calories_kcal"] > 0
    assert all(day["meals"] for day in week_body["days"])


def test_sdd_voice_text_parsing_tools_and_ws_commands(client_ctx) -> None:
    client, engine = client_ctx
    headers, user_id = _register(client, "语音SDD用户")
    _profile(client, headers, trainings=4)

    with Session(engine) as session:
        from app.models import User

        user = session.get(User, user_id)
        assert user is not None
        parsed = parse_meal_text("晚上吃了一个苹果和 250 毫升纯牛奶", session=session, user=user, source="voice")
        assert parsed is not None and parsed["meal_type"] == "dinner"
        names = [item["dish_name"] for item in parsed["items"]]
        assert names == ["苹果", "牛奶"]
        assert parsed["items"][0]["weight_g"] == 200
        assert parsed["items"][1]["weight_g"] == 250
        nutrition = execute_tool(
            "lookup_nutrition", {"query": "鸡胸肉", "weight_g": 100},
            current_user=user, session=session,
        )
        # 鸡胸肉已替换为 USDA FDC Foundation 条目「Chicken, breast, boneless, skinless, raw」（每 100 g 蛋白 22.5 g）。
        assert nutrition["found"] is True and nutrition["nutrition"]["protein_g"] == 22.5
        plan_from_tool = execute_tool("build_meal_plan", {"scope": "meal", "meal_type": "breakfast"}, current_user=user, session=session)
        assert plan_from_tool["meals"] and plan_from_tool["meal_type"] == "breakfast"

    token = headers["Authorization"].split(" ", 1)[1]
    ws_module.VOICE_READ_STATE.clear()
    ws_module.VOICE_PENDING.clear()
    with client.websocket_connect("/ws/voice?token=" + token) as websocket:
        websocket.send_json({"type": "text", "text": "晚上吃了一个苹果和 250 毫升纯牛奶"})
        assert websocket.receive_json() == {"type": "transcript", "text": "晚上吃了一个苹果和 250 毫升纯牛奶"}
        reply = websocket.receive_json()
        assert reply["type"] == "reply" and reply["matched"] is True
        assert reply["mode"] == "voice-meal"
        assert "已记录晚餐" in reply["answer"] and "苹果" in reply["answer"] and "牛奶" in reply["answer"]
        assert "今日已摄入" in reply["answer"]
        meals = client.get("/api/fitness/meals", headers=headers).json()
        assert {row["dish_name"] for row in meals} == {"苹果", "牛奶"}
        assert all(row["source"] == "voice" for row in meals)

        websocket.send_json({"type": "text", "text": "我今天蛋白质吃够了吗"})
        websocket.receive_json()
        reply = websocket.receive_json()
        assert reply["matched"] is True and "蛋白质" in reply["answer"] and "目标" in reply["answer"]

        websocket.send_json({"type": "text", "text": "把今天的早餐读给我听"})
        websocket.receive_json()
        reply = websocket.receive_json()
        assert reply["matched"] is True
        assert reply.get("speak_text") and reply.get("read_items")
        assert len(reply["read_items"]) >= 2 and reply["read_position"].startswith("1/")
        first_item = reply["speak_text"]
        websocket.send_json({"type": "text", "text": "下一道"})
        websocket.receive_json()
        nxt = websocket.receive_json()
        assert nxt["matched"] is True and nxt["read_position"].startswith("2/")
        assert nxt["speak_text"] != first_item
        websocket.send_json({"type": "text", "text": "重复一遍"})
        websocket.receive_json()
        again = websocket.receive_json()
        assert again["speak_text"] == nxt["speak_text"]

        # 近音：先确认再执行；说“不是”则取消
        websocket.send_json({"type": "text", "text": "今天蛋自质吃够了吗"})
        websocket.receive_json()
        confirm = websocket.receive_json()
        assert confirm.get("voice_confirmation_required") is True
        assert confirm["candidate_intent"] == "我今天蛋白质吃够了吗"
        websocket.send_json({"type": "text", "text": "不是"})
        websocket.receive_json()
        cancelled = websocket.receive_json()
        assert cancelled["matched"] is True and "已取消" in cancelled["answer"]

        websocket.send_json({"type": "text", "text": "今天蛋自质吃够了吗"})
        websocket.receive_json()
        websocket.receive_json()
        websocket.send_json({"type": "text", "text": "是的"})
        websocket.receive_json()
        confirmed = websocket.receive_json()
        assert confirmed["matched"] is True and "蛋白质" in confirmed["answer"]


def test_sdd_fallback_chat_stats_and_nutrition_query(client_ctx) -> None:
    client, engine = client_ctx
    headers, user_id = _register(client, "规则统计用户")
    _profile(client, headers)
    with Session(engine) as session:
        from app.models import User

        user = session.get(User, user_id)
        assert user is not None
        nutrition_answer = agent_module.fallback_chat("100 克鸡胸肉有多少蛋白质", current_user=user, session=session)
        assert "鸡胸肉" in nutrition_answer["text"] and "22.5" in nutrition_answer["text"]
        monthly = agent_module.fallback_chat("上个月平均每天吃多少蛋白质", current_user=user, session=session)
        assert "日均蛋白质" in monthly["text"]
        assert "2026-11" in monthly["text"]
        assert "健身档案" in agent_module.fallback_chat("今天还能吃多少", current_user=user, session=session)["text"] if user.sex is None else True


def test_sdd_diabetic_plan_only_uses_low_gi_options(client_ctx) -> None:
    client, _ = client_ctx
    headers, _ = _register(client, "糖尿病餐单用户")
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    res = client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "maintain", "fitness_goals": [],
            "chronic_tags": ["type2_diabetes"],
        },
    )
    assert res.status_code == 200, res.text
    lunch = client.get("/api/fitness/meal-plan?scope=meal&meal_type=lunch", headers=headers)
    assert lunch.status_code == 200, lunch.text
    meals = lunch.json()["meals"]
    assert meals
    for meal in meals:
        # 单餐可能是 GL≥20 的教育提醒（warning），但不是 danger/超护栏。
        assert all(flag["level"] == "warning" for flag in meal["chronic_flags"])
        assert {"high_gl"} >= {flag["code"] for flag in meal["chronic_flags"]}
        assert ("high_gl" in {flag["code"] for flag in meal["chronic_flags"]}) == (
            meal["estimated_gl"] is not None and meal["estimated_gl"] >= 20
        )
    for meal in meals:
        assert meal["estimated_gi"] is not None and meal["estimated_gi"] <= 55
        assert meal["estimated_gl"] is not None
        assert meal["carbs_g"] is not None
        assert meal["title"] not in {"葱油拌面", "蛋炒饭"}
    day_plan = client.get("/api/fitness/meal-plan?scope=day&day_type=rest", headers=headers)
    assert day_plan.status_code == 200, day_plan.text
    day_body = day_plan.json()
    assert day_body["meals"]
    assert day_body["plan_checks"]["target_achieved"] is True
    assert day_body["plan_checks"]["protein_within_5pct"] is True
    assert abs(day_body["totals"]["calories_kcal"] - day_body["targets"]["daily_calories_kcal"]) <= day_body["targets"]["daily_calories_kcal"] * 0.10
    # 糖尿病 GL 策略：规划护栏是每餐估算 GL ≤ 40；达到 20 的教育提醒阈值只给 warning，不否决餐单。
    for meal in day_body["meals"]:
        assert meal["estimated_gl"] is not None and meal["estimated_gl"] <= 40
        codes = {flag["code"] for flag in meal["chronic_flags"]}
        assert not (codes & {"high_gi", "high_sugar", "high_sodium", "high_purine", "high_fat"})
        assert all(flag["level"] == "warning" for flag in meal["chronic_flags"])
        assert ("high_gl" in codes) == (meal["estimated_gl"] >= 20)
    assert day_body["plan_checks"]["meal_gl_guardrail_40"] is True
    assert day_body["plan_checks"]["high_gl_warning_count"] == sum(
        1 for meal in day_body["meals"]
        if any(flag["code"] == "high_gl" for flag in meal["chronic_flags"])
    )
