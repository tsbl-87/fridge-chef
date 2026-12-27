"""今天练什么：动作库、状态降阶、轻打卡、连续目标与提醒设置。"""

from __future__ import annotations

from collections.abc import Generator
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import User, WorkoutCheckin
from app.services.workout_coach import (
    build_daily_plan,
    list_exercises,
    load_library,
    resolve_routine,
)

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


def test_library_has_twenty_exercises_and_complete_routines() -> None:
    library = load_library()
    exercises = list_exercises()
    assert exercises["count"] == len(library["exercises"]) == 20
    assert exercises["categories"] == ["热身", "主训练", "拉伸"]
    assert {item["category"] for item in exercises["exercises"]} == {"热身", "主训练", "拉伸"}
    ids = {item["id"] for item in exercises["exercises"]}
    assert len(ids) == 20
    for item in exercises["exercises"]:
        assert item["steps"] and item["breathing"] and item["mistakes"]
        assert item["easier"] and item["harder"] and item["safety"]
    routine_ids = {"recovery_10", "express_10", "starter_15", "fatburn_30", "strength_30", "daily_30"}
    assert set(library["routines"]) == routine_ids
    for rid in routine_ids:
        resolved = resolve_routine(rid)
        assert resolved["total_seconds"] > 0
        assert resolved["total_minutes"] == (resolved["total_seconds"] + 59) // 60
        assert [block["key"] for block in resolved["blocks"]] == ["warmup", "main", "cooldown"]
        used = {item["id"] for block in resolved["blocks"] for item in block["items"]}
        assert used <= ids
    assert resolve_routine("recovery_10")["total_minutes"] == 10
    assert resolve_routine("starter_15")["total_minutes"] == 16
    assert 27 <= resolve_routine("fatburn_30")["total_minutes"] <= 30


def test_state_self_check_switches_to_lighter_plan_or_rest() -> None:
    lose = build_daily_plan("lose_fat", energy="good", minutes=30, soreness="none")
    assert lose["kind"] == "workout"
    assert lose["workout"]["id"] == "fatburn_30" and lose["adapted"] is False
    assert build_daily_plan("gain_muscle")["workout"]["id"] == "strength_30"
    assert build_daily_plan("maintain")["workout"]["id"] == "daily_30"
    assert build_daily_plan(None)["workout"]["id"] == "daily_30"

    tired = build_daily_plan("lose_fat", energy="tired", minutes=30)
    assert tired["workout"]["id"] == "recovery_10" and tired["adapted"] is True
    assert "累" in tired["adaptation_reason"] or "酸痛" in tired["adaptation_reason"]

    sore = build_daily_plan("gain_muscle", soreness="mild", minutes=30)
    assert sore["workout"]["id"] == "starter_15" and sore["adapted"] is True
    assert build_daily_plan("gain_muscle", soreness="mild", minutes=10)["workout"]["id"] == "recovery_10"

    short = build_daily_plan("gain_muscle", minutes=10)
    assert short["workout"]["id"] == "express_10" and short["adapted"] is True
    assert build_daily_plan("gain_muscle", minutes=15)["workout"]["id"] == "starter_15"

    rest = build_daily_plan("lose_fat", has_pain=True)
    assert rest["kind"] == "rest" and rest["workout"] is None
    assert rest["adapted"] is True
    assert "就医" in rest["adaptation_reason"]
    assert rest["safety"]["stop_if"]
    try:
        build_daily_plan("maintain", energy="bad")
    except ValueError:
        pass
    else:  # pragma: no cover - 明确失败才说明校验有效
        raise AssertionError("非法 energy 应报错")


def test_checkin_flow_streak_week_badges_and_privacy_export() -> None:
    client, engine = _session_client()
    try:
        with client:
            headers = _register(client, "健身打卡用户")
            library = client.get("/api/fitness/coach/exercises", headers=headers)
            assert library.status_code == 200 and library.json()["count"] == 20

            today = client.get("/api/fitness/coach/today", headers=headers)
            assert today.status_code == 200
            body = today.json()
            assert body["workout"]["id"] == "daily_30"
            assert body["summary"]["stats"]["current_streak"] == 0
            assert body["summary"]["today_checkin"] is None
            assert body["safety"]["stop_if"]
            assert body["workout"]["blocks"][0]["items"][0]["steps"]

            tired = client.get(
                "/api/fitness/coach/today", headers=headers, params={"energy": "tired", "minutes": 30}
            ).json()
            assert tired["workout"]["id"] == "recovery_10" and tired["adapted"] is True
            pain = client.get(
                "/api/fitness/coach/today", headers=headers, params={"pain": "true"}
            ).json()
            assert pain["kind"] == "rest" and pain["workout"] is None
            bad_minutes = client.get(
                "/api/fitness/coach/today", headers=headers, params={"minutes": 25}
            )
            assert bad_minutes.status_code == 422

            first = client.post(
                "/api/fitness/coach/checkins",
                headers=headers,
                json={
                    "kind": "workout",
                    "workout_id": "daily_30",
                    "minutes": 29,
                    "energy_before": "good",
                    "soreness_before": "none",
                },
            )
            assert first.status_code == 201, first.text
            data = first.json()
            assert data["checkin"]["kind"] == "workout"
            assert data["checkin"]["workout_id"] == "daily_30"
            assert data["summary"]["stats"]["current_streak"] == 1
            assert data["summary"]["stats"]["weekly_workouts"] == 1
            assert data["summary"]["stats"]["total_workouts"] == 1
            assert data["summary"]["stats"]["total_minutes"] == 29
            badges = {item["id"]: item["earned"] for item in data["summary"]["badges"]}
            assert badges["first_step"] is True and badges["week_goal"] is False
            assert data["summary"]["calendar"][-1]["status"] == "workout"

            rest = client.post(
                "/api/fitness/coach/checkins",
                headers=headers,
                json={"kind": "rest", "minutes": 0, "energy_before": "tired"},
            )
            assert rest.status_code == 201, rest.text
            rest_data = rest.json()
            assert rest_data["checkin"]["kind"] == "rest"
            assert rest_data["checkin"]["minutes"] == 0
            assert rest_data["summary"]["stats"]["weekly_workouts"] == 0
            assert rest_data["summary"]["stats"]["weekly_rest_days"] == 1
            assert rest_data["summary"]["stats"]["current_streak"] == 1

            me = client.get("/api/auth/me", headers=headers).json()
            with Session(engine) as session:
                user = session.exec(select(User).where(User.username == "健身打卡用户")).one()
                assert user.id == me["id"]
                for back in (1, 2):
                    session.add(
                        WorkoutCheckin(
                            user_id=user.id or 0,
                            checkin_date=date.today() - timedelta(days=back),
                            kind="workout",
                            workout_id="daily_30",
                            workout_name="30分钟全身活力",
                            minutes=28,
                        )
                    )
                session.commit()
            streak = client.get("/api/fitness/coach/summary", headers=headers).json()
            assert streak["stats"]["current_streak"] == 3
            assert streak["stats"]["longest_streak"] == 3
            assert {item["id"]: item["earned"] for item in streak["badges"]}["streak3"] is True

            exported = client.get("/api/me/export", headers=headers).json()
            assert len(exported["workout_checkins"]) == 3
            assert exported["workout_preferences"] == []
    finally:
        app.dependency_overrides.clear()


def test_reminder_preferences_due_banner_and_validation() -> None:
    client, _ = _session_client()
    try:
        with client:
            headers = _register(client, "训练提醒用户")
            initial = client.get("/api/fitness/coach/preferences", headers=headers)
            assert initial.json() == {
                "preferences": {
                    "reminder_enabled": False,
                    "reminder_time": "19:30",
                    "reminder_days": [1, 3, 5],
                    "weekly_goal": 3,
                }
            }
            today = date.today()
            payload = {
                "reminder_enabled": True,
                "reminder_time": "00:00",
                "reminder_days": sorted({today.isoweekday(), 7}),
                "weekly_goal": 4,
            }
            saved = client.patch("/api/fitness/coach/preferences", headers=headers, json=payload)
            assert saved.status_code == 200, saved.text
            assert saved.json()["preferences"]["weekly_goal"] == 4
            expected_days = sorted({today.isoweekday(), 7})
            assert saved.json()["preferences"]["reminder_days"] == expected_days
            due = client.get("/api/fitness/coach/today", headers=headers).json()["summary"]
            assert due["reminder"]["enabled"] is True
            assert due["reminder"]["scheduled_today"] is True
            assert due["reminder"]["due"] is True
            assert due["reminder"]["banner"] is True
            assert "还没打卡" in due["reminder"]["message"]

            rest = client.post(
                "/api/fitness/coach/checkins",
                headers=headers,
                json={"kind": "rest"},
            )
            done = rest.json()["summary"]
            assert done["reminder"]["due"] is False
            assert done["reminder"]["banner"] is False
            assert "已打卡" in done["reminder"]["message"]
            exported = client.get("/api/me/export", headers=headers).json()
            assert exported["workout_preferences"][0]["weekly_goal"] == 4

            invalid_time = client.patch(
                "/api/fitness/coach/preferences",
                headers=headers,
                json={**payload, "reminder_time": "25:99"},
            )
            assert invalid_time.status_code == 422
            invalid_day = client.patch(
                "/api/fitness/coach/preferences",
                headers=headers,
                json={**payload, "reminder_days": [0, 8]},
            )
            assert invalid_day.status_code == 422
            unknown = client.post(
                "/api/fitness/coach/checkins",
                headers=headers,
                json={"kind": "workout", "workout_id": "not_a_routine", "minutes": 10},
            )
            assert unknown.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_workout_ui_assets_are_referenced() -> None:
    html = (ROOT / "app" / "static" / "fitness.html").read_text(encoding="utf-8")
    js = (ROOT / "app" / "static" / "fitness.js").read_text(encoding="utf-8")
    nav = (ROOT / "app" / "static" / "app-nav.js").read_text(encoding="utf-8")
    assert "/static/fitness.js" in html and "/static/fitness.css" in html
    assert "/api/fitness/coach/today" in js and "/api/fitness/coach/checkins" in js
    assert "/ui/fitness" in nav
    assert "今天练什么" in html
