"""医疗线每日小行动：按病例生成、轻打卡、今日上限状态与安全边界。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.models import MealLog, utcnow

ROOT = Path(__file__).resolve().parents[1]


def _session_client() -> tuple[TestClient, object]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)

    def override() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override
    return TestClient(app), engine


def _register(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_medical_today_plan_checkin_and_daily_status() -> None:
    client, engine = _session_client()
    try:
        with client:
            headers = _register(client, "医疗行动用户")
            inactive = client.get("/api/medical/today", headers=headers)
            assert inactive.status_code == 200, inactive.text
            body = inactive.json()
            assert body["active"] is False
            assert body["status"] == "inactive"
            assert body["actions"] == []
            assert body["checkin"] is None
            assert body["today"]["meal_count"] == 0
            no_checkin = client.post(
                "/api/medical/today/checkins",
                headers=headers,
                json={"completed_action_ids": ["hypertension.salt"]},
            )
            assert no_checkin.status_code == 400

            entered = client.post(
                "/api/profile/direction", headers=headers, json={"direction": "medical"}
            )
            assert entered.status_code == 200, entered.text
            no_tags = client.get("/api/medical/today", headers=headers).json()
            assert no_tags["active"] is True and no_tags["status"] == "no_tags"
            assert no_tags["actions"] == []
            assert "慢病情况" in no_tags["message"]

            saved_tags = client.post(
                "/api/medical/chronic-tags",
                headers=headers,
                json={"tags": ["hypertension", "type2_diabetes"], "medical_notes": "按医嘱"},
            )
            assert saved_tags.status_code == 200, saved_tags.text
            plan = client.get("/api/medical/today", headers=headers).json()
            assert plan["active"] is True
            assert plan["tags"] == ["type2_diabetes", "hypertension"]
            assert plan["status"] == "no_logs"
            assert len(plan["actions"]) == 4
            assert len({item["id"] for item in plan["actions"]}) == 4
            assert all(item["title"] and item["detail"] and item["tag_label"] for item in plan["actions"])
            assert plan["progress"] == {"completed": 0, "total": 4}
            assert plan["today"]["limits"]["sodium_mg"] == 2000.0
            assert plan["today"]["limits"]["added_sugar_g"] == 25.0
            assert plan["today"]["limits"]["fat_g"] is None
            assert plan["week"]["completed_days"] == 0
            assert len(plan["week"]["days"]) == 7
            assert "通用日常饮食小行动" in plan["notice"]
            assert "不构成医疗诊断" in plan["disclaimer"]

            first_ids = [plan["actions"][0]["id"], plan["actions"][1]["id"]]
            saved = client.post(
                "/api/medical/today/checkins",
                headers=headers,
                json={"completed_action_ids": first_ids},
            )
            assert saved.status_code == 201, saved.text
            checked = saved.json()
            assert checked["checkin"]["action_ids"] == first_ids
            assert checked["checkin"]["completed_count"] == 2
            assert checked["progress"] == {"completed": 2, "total": 4}
            assert checked["week"]["completed_days"] == 1
            assert checked["week"]["days"][-1]["completed"] is True

            updated = client.post(
                "/api/medical/today/checkins",
                headers=headers,
                json={"completed_action_ids": [first_ids[0], first_ids[0]]},
            )
            assert updated.status_code == 201
            assert updated.json()["checkin"]["action_ids"] == [first_ids[0]]
            assert updated.json()["progress"] == {"completed": 1, "total": 4}
            unknown = client.post(
                "/api/medical/today/checkins",
                headers=headers,
                json={"completed_action_ids": ["gout.high_purine"]},
            )
            assert unknown.status_code == 400
            assert "不属于今天" in unknown.json()["detail"]
            bogus = client.post(
                "/api/medical/today/checkins",
                headers=headers,
                json={"completed_action_ids": ["not-a-real-action"]},
            )
            assert bogus.status_code == 400

            # 加入一条今日高钠/高糖记录 → 今日行动状态应显示饮食上限提醒。
            me = client.get("/api/auth/me", headers=headers).json()
            with Session(engine) as session:
                session.add(
                    MealLog(
                        user_id=me["id"],
                        dish_name="咸菜配甜饮料",
                        meal_type="lunch",
                        calories_kcal=600,
                        sodium_mg=2600,
                        added_sugar_g=32,
                        eaten_at=utcnow(),
                    )
                )
                session.commit()
            attention = client.get("/api/medical/today", headers=headers).json()
            assert attention["status"] == "attention"
            assert attention["today"]["meal_count"] == 1
            assert attention["today"]["totals"]["sodium_mg"] == 2600
            assert len(attention["today"]["flags"]) >= 2
            flag_codes = {flag["code"] for flag in attention["today"]["flags"]}
            assert "daily_sodium_exceeded" in flag_codes and "daily_sugar_exceeded" in flag_codes
            assert "饮食上限提醒" in attention["message"]

            exported = client.get("/api/me/export", headers=headers).json()
            assert len(exported["medical_action_checkins"]) == 1
            assert exported["medical_action_checkins"][0]["action_ids"] == [first_ids[0]]
            assert len(exported["medical_preferences"]) == 0

            left = client.post(
                "/api/profile/direction", headers=headers, json={"direction": "healthy"}
            )
            assert left.status_code == 200
            left_today = client.get("/api/medical/today", headers=headers).json()
            assert left_today["active"] is False and left_today["actions"] == []
            left_checkin = client.post(
                "/api/medical/today/checkins",
                headers=headers,
                json={"completed_action_ids": [first_ids[0]]},
            )
            assert left_checkin.status_code == 400
            back = client.post(
                "/api/profile/direction", headers=headers, json={"direction": "medical"}
            )
            assert back.status_code == 200
            back_today = client.get("/api/medical/today", headers=headers).json()
            assert back_today["active"] is True
            assert back_today["progress"]["completed"] == 1
            assert back_today["tags"] == ["type2_diabetes", "hypertension"]
    finally:
        app.dependency_overrides.clear()


def test_medical_today_ui_assets_are_connected() -> None:
    html = (ROOT / "app" / "static" / "health-rules.html").read_text(encoding="utf-8")
    js = (ROOT / "app" / "static" / "health-rules.js").read_text(encoding="utf-8")
    for element_id in (
        "medicalTodayCard", "medicalTodayStatus", "medicalTodayIntro",
        "medicalTodaySummary", "medicalTodayFlags", "medicalTodayActions",
        "saveMedicalTodayBtn", "medicalTodayWeek", "medicalTodayNotice",
    ):
        assert f'id="{element_id}"' in html
    assert "/static/medical-today.css" in html
    assert "/api/medical/today" in js
    assert "/api/medical/today/checkins" in js
    assert "今天怎么管" in html
