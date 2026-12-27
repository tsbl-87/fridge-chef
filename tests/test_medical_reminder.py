"""医疗提醒范围：默认关闭、仅医疗方向可开、归档立即停提醒、恢复需重申。"""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app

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


def test_medical_reminder_scope_archive_and_restore() -> None:
    client, _ = _session_client()
    try:
        with client:
            headers = _register(client, "医疗提醒用户")
            initial = client.get("/api/medical/reminder", headers=headers)
            assert initial.status_code == 200, initial.text
            body = initial.json()
            assert body["preferences"] == {
                "reminder_enabled": False,
                "reminder_time": "09:00",
                "reminder_weekday": 1,
                "last_acknowledged_on": None,
            }
            assert body["lifecycle"] == {
                "direction": "healthy",
                "archived": False,
                "archived_at": None,
                "in_medical": False,
                "reminder_allowed": False,
            }
            assert body["reminder"]["enabled"] is False
            assert body["reminder"]["preference_enabled"] is False
            assert body["reminder"]["banner"] is False
            assert body["reminder"]["suppressed_reason"] == "disabled"
            no_reminder = client.post("/api/medical/reminder/acknowledge", headers=headers)
            assert no_reminder.status_code == 400

            today = date.today()
            payload = {
                "reminder_enabled": True,
                "reminder_time": "00:00",
                "reminder_weekday": today.isoweekday(),
            }
            outside = client.patch(
                "/api/medical/reminder/preferences", headers=headers, json=payload
            )
            assert outside.status_code == 400
            assert "不在医疗方向" in outside.json()["detail"]
            entered = client.post("/api/profile/direction", headers=headers, json={"direction": "medical"})
            assert entered.status_code == 200, entered.text
            in_medical_off = client.get("/api/medical/reminder", headers=headers).json()
            assert in_medical_off["lifecycle"]["in_medical"] is True
            assert in_medical_off["reminder"]["enabled"] is False
            assert in_medical_off["reminder"]["banner"] is False
            assert in_medical_off["reminder"]["suppressed_reason"] == "disabled"

            saved = client.patch(
                "/api/medical/reminder/preferences", headers=headers, json=payload
            )
            assert saved.status_code == 200, saved.text
            due = saved.json()
            assert due["preferences"]["reminder_enabled"] is True
            assert due["reminder"]["enabled"] is True
            assert due["reminder"]["preference_enabled"] is True
            assert due["reminder"]["scheduled_today"] is True
            assert due["reminder"]["due"] is True
            assert due["reminder"]["banner"] is True
            assert due["reminder"]["suppressed_reason"] is None
            assert "本周医疗提醒" in due["reminder"]["message"]
            assert "还没有选择病例" in due["reminder"]["message"]
            assert due["reminder"]["weekday_label"] == ["", "周一", "周二", "周三", "周四", "周五", "周六", "周日"][today.isoweekday()]

            tags = client.post(
                "/api/medical/chronic-tags",
                headers=headers,
                json={"tags": ["hypertension"], "medical_notes": "医生建议少盐"},
            )
            assert tags.status_code == 200, tags.text
            enriched = client.get("/api/medical/reminder", headers=headers).json()
            assert enriched["reminder"]["banner"] is True
            assert "本周医疗提醒" in enriched["reminder"]["message"]
            assert "还没有选择病例" not in enriched["reminder"]["message"]

            ack = client.post("/api/medical/reminder/acknowledge", headers=headers)
            assert ack.status_code == 200, ack.text
            acked = ack.json()
            assert acked["preferences"]["last_acknowledged_on"] == today.isoformat()
            assert acked["reminder"]["enabled"] is True
            assert acked["reminder"]["due"] is False
            assert acked["reminder"]["banner"] is False
            assert acked["reminder"]["suppressed_reason"] == "acknowledged"
            assert acked["reminder"]["next_at"] is not None

            # 离开医疗方向后即使已开启也不提醒，且 next/due/banner 全部清空。
            for direction in ("fitness", "healthy"):
                switched = client.post(
                    "/api/profile/direction", headers=headers, json={"direction": direction}
                )
                assert switched.status_code == 200, switched.text
                summary = client.get("/api/medical/reminder", headers=headers).json()
                assert summary["preferences"]["reminder_enabled"] is True
                assert summary["reminder"]["preference_enabled"] is True
                assert summary["reminder"]["enabled"] is False
                assert summary["reminder"]["scheduled_today"] is False
                assert summary["reminder"]["due"] is False
                assert summary["reminder"]["banner"] is False
                assert summary["reminder"]["next_at"] is None
                assert summary["reminder"]["message"] == ""
                assert summary["reminder"]["suppressed_reason"] == "outside_medical"
                assert summary["lifecycle"]["in_medical"] is False

            back = client.post("/api/profile/direction", headers=headers, json={"direction": "medical"})
            assert back.status_code == 200, back.text
            resumed = client.get("/api/medical/reminder", headers=headers).json()
            assert resumed["reminder"]["enabled"] is True
            assert resumed["reminder"]["due"] is False
            assert resumed["reminder"]["banner"] is False
            assert resumed["reminder"]["suppressed_reason"] == "acknowledged"

            archived = client.post("/api/medical/archive", headers=headers)
            assert archived.status_code == 200, archived.text
            archived_summary = archived.json()
            assert archived_summary["lifecycle"]["archived"] is True
            assert archived_summary["lifecycle"]["archived_at"] is not None
            assert archived_summary["lifecycle"]["in_medical"] is False
            assert archived_summary["preferences"]["reminder_enabled"] is False
            assert archived_summary["preferences"]["last_acknowledged_on"] is None
            assert archived_summary["reminder"]["enabled"] is False
            assert archived_summary["reminder"]["preference_enabled"] is False
            assert archived_summary["reminder"]["banner"] is False
            assert archived_summary["reminder"]["due"] is False
            assert archived_summary["reminder"]["suppressed_reason"] == "archived"
            rules_after_archive = client.get("/api/medical/rules", headers=headers).json()
            assert rules_after_archive["tags"] == ["hypertension"]
            assert rules_after_archive["medical_notes"] == "医生建议少盐"
            exported = client.get("/api/me/export", headers=headers).json()
            assert len(exported["medical_preferences"]) == 1
            assert exported["medical_preferences"][0]["archived_at"] is not None
            assert exported["medical_preferences"][0]["reminder_enabled"] is False

            cannot_enable = client.patch(
                "/api/medical/reminder/preferences", headers=headers, json=payload
            )
            assert cannot_enable.status_code == 400
            assert "已归档" in cannot_enable.json()["detail"]
            still_archived = client.get("/api/medical/reminder", headers=headers).json()
            assert still_archived["reminder"]["banner"] is False

            restored = client.post("/api/medical/restore", headers=headers)
            assert restored.status_code == 200, restored.text
            restored_summary = restored.json()
            assert restored_summary["lifecycle"]["archived"] is False
            assert restored_summary["lifecycle"]["archived_at"] is None
            assert restored_summary["lifecycle"]["in_medical"] is True
            # 恢复不自动重新开启。
            assert restored_summary["preferences"]["reminder_enabled"] is False
            assert restored_summary["reminder"]["enabled"] is False
            assert restored_summary["reminder"]["banner"] is False
            assert restored_summary["reminder"]["suppressed_reason"] == "disabled"
            rules_after_restore = client.get("/api/medical/rules", headers=headers).json()
            assert rules_after_restore["tags"] == ["hypertension"]
            assert rules_after_restore["medical_notes"] == "医生建议少盐"
            reenabled = client.patch(
                "/api/medical/reminder/preferences", headers=headers, json=payload
            )
            assert reenabled.status_code == 200, reenabled.text
            assert reenabled.json()["reminder"]["enabled"] is True
            assert reenabled.json()["reminder"]["banner"] is True

            invalid_time = client.patch(
                "/api/medical/reminder/preferences",
                headers=headers,
                json={**payload, "reminder_time": "25:99"},
            )
            assert invalid_time.status_code == 422
            invalid_weekday = client.patch(
                "/api/medical/reminder/preferences",
                headers=headers,
                json={**payload, "reminder_weekday": 8},
            )
            assert invalid_weekday.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_medical_reminder_ui_assets_and_report_gate() -> None:
    html = (ROOT / "app" / "static" / "health-rules.html").read_text(encoding="utf-8")
    js = (ROOT / "app" / "static" / "health-rules.js").read_text(encoding="utf-8")
    report_js = (ROOT / "app" / "static" / "report-plus.js").read_text(encoding="utf-8")
    for element_id in (
        "medicalReminderSection", "medicalReminderHeading", "medicalReminderText",
        "caseReminderList", "archiveMedicalBtn", "restoreMedicalBtn",
    ):
        assert f'id="{element_id}"' in html
    for removed_id in (
        "medicalReminderEnabled", "medicalReminderWeekday", "medicalReminderTime",
        "medicalReminderBanner", "medicalReminderAckBtn", "medicalReminderForm",
    ):
        assert f'id="{removed_id}"' not in html
    assert "/static/medical-reminder.css" in html
    assert "/api/medical/reminder/preferences" not in js
    assert "/api/medical/reminder/acknowledge" not in js
    assert "case_reminders" in js
    assert "/api/medical/archive" in js and "/api/medical/restore" in js
    assert "/api/medical/reminder" in report_js
    assert "/api/medical/risk-review" in report_js
    assert "case_reminders" in report_js


def test_case_reminders_come_from_case_tags_and_medical_notes() -> None:
    client, _ = _session_client()
    try:
        with client:
            headers = _register(client, "病例提醒内容用户")
            saved = client.post(
                "/api/medical/chronic-tags",
                headers=headers,
                json={
                    "tags": ["高血压", "2型糖尿病"],
                    "medical_notes": "医嘱：少盐，少喝含糖饮料",
                },
            )
            assert saved.status_code == 200, saved.text
            summary = client.get("/api/medical/reminder", headers=headers).json()
            case = summary["case_reminders"]
            assert case["available"] is True and case["count"] == 3
            labels = [item["label"] for item in case["items"]]
            assert labels == ["2型糖尿病", "高血压", "病例 / 医嘱说明"]
            assert "控糖" in case["items"][0]["text"]
            assert "控盐" in case["items"][1]["text"]
            assert case["items"][2]["text"] == "医嘱：少盐，少喝含糖饮料"

            cleared = client.post(
                "/api/medical/chronic-tags",
                headers=headers,
                json={"tags": [], "medical_notes": ""},
            )
            assert cleared.status_code == 200
            empty = client.get("/api/medical/reminder", headers=headers).json()
            assert empty["case_reminders"] == {
                "available": False,
                "count": 0,
                "notes": "",
                "items": [],
            }
    finally:
        app.dependency_overrides.clear()
