"""SDD V1.0：饮食记录扩展、统计、慢病规则、训练/休息日标准与运动消耗联动。"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import MealLog, User
from app.services.agent import run_agent
from app.services.food_nutrition import seed_food_nutrition
from data.seed import seed_recipes


@pytest.fixture()
def client_ctx() -> Generator:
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
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str) -> tuple[dict[str, str], int]:
    res = client.post("/api/auth/register", json={"username": username, "password": "secret123"})
    assert res.status_code == 201, res.text
    body = res.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def _profile(
    client: TestClient,
    headers: dict[str, str],
    *,
    chronic_tags: list[str] | None = None,
    goal: str = "gain_muscle",
    trainings: int | None = None,
) -> dict:
    payload: dict = {
        "sex": "male",
        "age": 25,
        "height_cm": 175,
        "weight_kg": 70,
        "activity_level": "moderate",
        "goal": goal,
        "fitness_goals": [goal] if goal != "maintain" else [],
    }
    if chronic_tags is not None:
        payload["chronic_tags"] = chronic_tags
    if trainings is not None:
        payload["training_days_per_week"] = trainings
    switched = client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    )
    assert switched.status_code == 200, switched.text
    res = client.put("/api/profile", headers=headers, json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def test_sdd_profile_chronic_tags_and_day_type_targets(client_ctx) -> None:
    client, _ = client_ctx
    headers, _ = _register(client, "慢病档案用户")
    saved = _profile(
        client,
        headers,
        chronic_tags=["高血压", "type2_diabetes"],
        trainings=4,
    )
    assert saved["profile"]["training_days_per_week"] == 4
    targets = saved["targets"]
    assert targets["carbs_target_g"] > 0 and targets["fat_target_g"] > 0
    assert targets["fiber_target_g"] == 25

    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    rules = client.get("/api/medical/rules", headers=headers)
    assert rules.status_code == 200
    body = rules.json()
    assert body["tags"] == ["hypertension", "type2_diabetes"]
    assert body["limits"]["sodium_mg"] == 2000
    assert body["limits"]["added_sugar_g"] == 25
    assert len(body["options"]) == 4
    assert body["meal_order_advice"]

    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    rest = client.get("/api/fitness/day-targets?day_type=rest", headers=headers).json()
    training = client.get("/api/fitness/day-targets?day_type=training", headers=headers).json()
    assert training["day_type"] == "training" and training["day_type_label"] == "训练日"
    assert training["calorie_target_kcal"] == rest["calorie_target_kcal"] + 150
    assert training["carbs_target_g"] > rest["carbs_target_g"]
    assert training["protein_target_g"] == rest["protein_target_g"]

    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    cleared = client.post("/api/medical/chronic-tags", headers=headers, json={"tags": []})
    assert cleared.status_code == 200 and cleared.json()["tags"] == []
    invalid = client.post("/api/medical/chronic-tags", headers=headers, json={"tags": ["感冒"]})
    assert invalid.status_code == 422


def test_case_entry_saves_medical_notes_with_chronic_tags(client_ctx) -> None:
    client, _ = client_ctx
    headers, _ = _register(client, "病例录入用户")
    _profile(client, headers)
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200
    saved = client.post(
        "/api/medical/chronic-tags",
        headers=headers,
        json={"tags": ["高血压"], "medical_notes": " 医嘱：少盐，按时复诊  "},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["tags"] == ["hypertension"]
    assert body["medical_notes"] == "医嘱：少盐，按时复诊"
    assert body["message"] == "已保存病例。"
    rules = client.get("/api/medical/rules", headers=headers).json()
    assert rules["medical_notes"] == "医嘱：少盐，按时复诊"
    assert client.get("/api/profile", headers=headers).status_code == 403

    cleared = client.post(
        "/api/medical/chronic-tags", headers=headers, json={"tags": [], "medical_notes": ""}
    )
    assert cleared.status_code == 200
    assert cleared.json()["medical_notes"] == ""
    assert cleared.json()["message"] == "已清空病例。"
    assert client.get("/api/medical/rules", headers=headers).json()["medical_notes"] == ""


def test_sdd_meal_crud_macros_risk_flags_and_progress(client_ctx) -> None:
    client, _ = client_ctx
    headers, _ = _register(client, "慢病记餐用户")
    _profile(client, headers, chronic_tags=["type2_diabetes", "hypertension", "gout", "hyperlipidemia"])
    today = datetime.now().astimezone().date().isoformat()
    created = client.post(
        "/api/fitness/meals",
        headers=headers,
        json={
            "dish_name": "米饭配甜饮",
            "meal_type": "lunch",
            "calories_kcal": 300,
            "protein_g": 6,
            "carbs_g": 70,
            "fat_g": 1,
            "added_sugar_g": 30,
            "sodium_mg": 2500,
            "gi_value": 85,
            "purine_level": "high",
            "weight_g": 250,
            "source": "voice",
        },
    )
    assert created.status_code == 201, created.text
    meal = created.json()
    assert meal["carbs_g"] == 70 and meal["fat_g"] == 1 and meal["weight_g"] == 250
    assert meal["source"] == "voice"
    codes = {flag["code"] for flag in meal["risk_flags"]}
    assert {"high_gi", "high_sugar", "high_sodium", "high_purine"} <= codes
    assert {"daily_sugar_exceeded", "daily_sodium_exceeded"} <= codes

    got = client.get(f"/api/fitness/meals/{meal['id']}", headers=headers)
    assert got.status_code == 200 and got.json()["dish_name"] == "米饭配甜饮"

    patched = client.patch(
        f"/api/fitness/meals/{meal['id']}",
        headers=headers,
        json={
            "servings": 2,
            "calories_kcal": 400,
            "protein_g": 8,
            "carbs_g": 40,
            "fat_g": 2,
            "added_sugar_g": 0,
            "sodium_mg": 100,
            "gi_value": 40,
            "purine_level": "low",
            "dish_name": "清淡米饭",
        },
    )
    assert patched.status_code == 200, patched.text
    updated = patched.json()
    assert updated["servings"] == 2 and updated["dish_name"] == "清淡米饭"
    assert updated["risk_flags"] == []

    progress = client.get(f"/api/fitness/progress?date={today}", headers=headers)
    assert progress.status_code == 200, progress.text
    data = progress.json()
    assert data["carbs_g"]["consumed"] == 40 and data["fat_g"]["consumed"] == 2
    assert "balance" in data and data["balance"]["score"] >= 0
    assert data["warnings"] == []
    assert data["chronic_tags"] == ["type2_diabetes", "hypertension", "gout", "hyperlipidemia"]

    # 多吃一份 → 添加糖未超，但因人数放大，仍按当餐/当日规则重新计算。
    scaled = client.patch(f"/api/fitness/meals/{meal['id']}", headers=headers, json={"servings": 4})
    assert scaled.status_code == 200
    assert scaled.json()["calories_kcal"] == 800

    assert client.delete(f"/api/fitness/meals/{meal['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/fitness/meals/{meal['id']}", headers=headers).status_code == 404
    after = client.get(f"/api/fitness/progress?date={today}", headers=headers).json()
    assert after["meal_count"] == 0 and after["warnings"] == []


def test_sdd_exercise_burn_adjusts_targets_and_can_be_deleted(client_ctx) -> None:
    client, _ = client_ctx
    headers, _ = _register(client, "运动消耗用户")
    _profile(client, headers)
    base = client.get("/api/fitness/progress", headers=headers).json()
    assert base["calories"]["target"] == 2844 and base["protein_g"]["target"] == 126
    assert base["burned_kcal"] == 0.0

    created = client.post(
        "/api/fitness/workouts",
        headers=headers,
        json={"exercise_name": "快走", "duration_minutes": 30, "intensity": "medium", "calories_burned": 180},
    )
    assert created.status_code == 201, created.text
    workout = created.json()
    assert workout["calories_burned"] == 180
    after = client.get("/api/fitness/progress", headers=headers).json()
    assert after["burned_kcal"] == 180
    assert after["calories"]["target"] == 3024
    assert after["protein_g"]["target"] == pytest.approx(126 + 180 * 0.03)
    assert after["adjusted_protein_g"]["target"] == after["protein_g"]["target"]

    listed = client.get(
        "/api/fitness/workouts?date=" + datetime.now().astimezone().date().isoformat(),
        headers=headers,
    )
    assert listed.status_code == 200 and listed.json()["count"] == 1
    assert listed.json()["total_burned_kcal"] == 180

    auto = client.post(
        "/api/fitness/workouts",
        headers=headers,
        json={"exercise_name": "慢跑", "duration_minutes": 20, "intensity": "medium"},
    )
    assert auto.status_code == 201 and auto.json()["calories_burned"] > 0
    assert client.delete(f"/api/fitness/workouts/{workout['id']}", headers=headers).status_code == 204
    end = client.get("/api/fitness/progress", headers=headers).json()
    assert end["burned_kcal"] == auto.json()["calories_burned"]


def test_sdd_monthly_report_balance_and_extreme_deficit(client_ctx) -> None:
    client, engine = client_ctx
    headers, user_id = _register(client, "月报均衡用户")
    _profile(client, headers, goal="lose_fat")
    # 5 类食物都出现 → 均衡度 100
    for name, kcal, protein, meal_type in (
        ("苹果", 90, 0.5, "breakfast"),
        ("牛奶", 120, 6.0, "breakfast"),
        ("燕麦", 150, 5.0, "lunch"),
        ("西兰花", 90, 4.0, "lunch"),
        ("鸡蛋", 140, 12.0, "dinner"),
    ):
        r = client.post(
            "/api/fitness/meals", headers=headers,
            json={"dish_name": name, "calories_kcal": kcal, "protein_g": protein, "meal_type": meal_type},
        )
        assert r.status_code == 201
    progress = client.get("/api/fitness/progress", headers=headers).json()
    assert progress["balance"]["score"] == 100
    assert progress["balance"]["gaps"] == []

    # 上个月月报：直接写 3 天记录，验证日均与记录不足提示
    with Session(engine) as session:
        for day in (5, 10, 15):
            session.add(MealLog(
                user_id=user_id, dish_name="历史餐", calories_kcal=600, protein_g=30,
                carbs_g=60, fat_g=20, fiber_g=7, meal_type="lunch",
                eaten_at=datetime(2026, 11, day, 12, tzinfo=UTC),
            ))
        session.commit()
    report = client.get("/api/fitness/report/monthly?month=2026-11", headers=headers)
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["recorded_days"] == 3 and body["data_sufficient"] is True
    assert body["daily_average"]["protein_g"] == 30.0
    assert body["daily_average"]["calories_kcal"] == 600.0
    assert body["daily_average"]["carbs_g"] == 60.0
    assert body["targets"]["protein_target_g"] == 126
    assert client.get("/api/fitness/report/monthly?month=bad", headers=headers).status_code == 422

    # 减脂档连续 3 天低于 BMR → 极端饮食预警
    with Session(engine) as session:
        user = session.get(User, user_id)
        assert user is not None
        today = datetime.now().astimezone().date()
        for offset in (1, 2):
            session.add(MealLog(
                user_id=user_id, dish_name="过少的一餐", calories_kcal=300, protein_g=10,
                meal_type="dinner", eaten_at=datetime.combine(today - timedelta(days=offset), datetime.min.time(), tzinfo=datetime.now().astimezone().tzinfo),
            ))
        session.commit()
    # 今天本身已有 ~590 kcal，仍低于 BMR；共 3 天
    warned = client.get("/api/fitness/progress", headers=headers).json()
    assert any(flag["code"] == "extreme_deficit" for flag in warned["warnings"])


def test_sdd_medical_validation_red_black_list_and_weekly_risk_review(client_ctx) -> None:
    client, engine = client_ctx
    headers, user_id = _register(client, "慢病风控用户")
    _profile(client, headers, chronic_tags=["type2_diabetes", "hypertension", "gout", "hyperlipidemia"])
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "medical"}
    ).status_code == 200

    preview = client.post(
        "/api/medical/validate-meal",
        headers=headers,
        json={"dish_name": "海鲜火锅", "calories_kcal": 600, "protein_g": 30, "fat_g": 30, "servings": 1},
    )
    assert preview.status_code == 200, preview.text
    flags = {flag["code"] for flag in preview.json()["risk_flags"]}
    assert {"high_sodium", "high_purine", "high_fat"} <= flags
    assert preview.json()["estimated"]["purine_level"] == "high"

    lists = client.get("/api/medical/red-black-list", headers=headers).json()
    assert lists["enabled"] is True
    assert {row["tag"] for row in lists["lists"]} == {"type2_diabetes", "hypertension", "gout", "hyperlipidemia"}
    for row in lists["lists"]:
        assert row["red"] and row["black"]
    black_names = {item["name"] for row in lists["lists"] for item in row["black"]}
    assert "咸菜" in black_names

    today = datetime.now().astimezone().date()
    with Session(engine) as session:
        for offset, sodium in ((0, 2500), (1, 2400)):
            for split in ("lunch", "dinner"):
                session.add(MealLog(
                    user_id=user_id, dish_name="高盐测试餐", calories_kcal=900, protein_g=30,
                    carbs_g=80, fat_g=20, fiber_g=2, sodium_mg=sodium, added_sugar_g=30,
                    gi_value=80, purine_level="high", meal_type=split,
                    eaten_at=datetime.combine(today - timedelta(days=offset), datetime.min.time(), tzinfo=datetime.now().astimezone().tzinfo),
                ))
        session.commit()
    review = client.get(f"/api/medical/risk-review?date={today.isoformat()}", headers=headers)
    assert review.status_code == 200, review.text
    body = review.json()
    assert body["enabled"] is True
    assert body["exceeded_days"]["sodium_mg"] == 2
    assert body["exceeded_days"]["added_sugar_g"] == 2
    assert body["exceeded_days"]["purine_mg"] == 2
    assert body["advice"]

    # 正常上限校验：普通饮食不误报
    normal = client.post(
        "/api/medical/validate-meal",
        headers=headers,
        json={"dish_name": "清蒸鲈鱼", "calories_kcal": 250, "protein_g": 30, "fat_g": 6, "servings": 1},
    )
    assert normal.status_code == 200
    normal_codes = {flag["code"] for flag in normal.json()["risk_flags"]}
    assert "high_purine" not in normal_codes and "high_gi" not in normal_codes


def test_sdd_medical_redline_blocks_before_any_model_call(client_ctx) -> None:
    client, engine = client_ctx
    _, user_id = _register(client, "红线拦截用户")
    called = {"count": 0}

    class MustNotBeCalled:
        async def stream_chat(self, *args, **kwargs):
            called["count"] += 1
            raise AssertionError("医疗红线问题不应进入模型调用")

    async def collect() -> list[dict]:
        with Session(engine) as session:
            user = session.get(User, user_id)
            assert user is not None
            return [
                event
                async for event in run_agent(
                    "我能不能把二甲双胍减一片？", current_user=user, session=session, client=MustNotBeCalled()
                )
            ]

    events = anyio.run(collect)
    assert called["count"] == 0
    text = "".join(event.get("text", "") for event in events)
    assert text == "请及时咨询专业医生或注册营养师，我无法提供医疗诊断与治疗方案"
    assert events[-1]["type"] == "done" and events[-1].get("engine") == "rule"
