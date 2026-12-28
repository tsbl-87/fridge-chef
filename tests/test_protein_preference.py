"""优质蛋白优先偏好：默认开启、可关闭、审计、导出与关闭后不参与排序/徽标。"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from data.seed import seed_recipes

ROOT = Path(__file__).resolve().parents[1]


def _client() -> tuple[TestClient, object]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed_session:
        seed_recipes(seed_session)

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


def test_preference_toggle_changes_ranking_badge_export_and_audit() -> None:
    client, _ = _client()
    try:
        with client:
            headers = _register(client, "蛋白偏好开关")
            initial = client.get("/api/me/preferences", headers=headers)
            assert initial.status_code == 200
            assert initial.json() == {"prefer_high_quality_protein": True}

            on = client.post(
                "/api/recipes/recommend",
                headers=headers,
                json={"limit": 3, "goal": "maintain"},
            )
            assert on.status_code == 200
            on_rows = on.json()["recommendations"]
            assert on_rows[0]["recipe"]["title"] == "虾仁滑蛋"
            assert on_rows[0]["protein_badge"] == "优质蛋白优先"
            assert "优质蛋白主料" in on_rows[0]["reason"]

            off = client.patch(
                "/api/me/preferences",
                headers=headers,
                json={"prefer_high_quality_protein": False},
            )
            assert off.status_code == 200
            assert off.json() == {"prefer_high_quality_protein": False}
            assert client.get("/api/me/preferences", headers=headers).json() == {
                "prefer_high_quality_protein": False
            }

            disabled = client.post(
                "/api/recipes/recommend",
                headers=headers,
                json={"limit": 3, "goal": "maintain"},
            ).json()["recommendations"]
            assert disabled[0]["recipe"]["title"] == "蒸红薯"
            assert disabled[0]["protein_badge"] == ""
            assert "优质蛋白主料" not in disabled[0]["reason"]
            assert len(disabled) == 3

            exported = client.get("/api/me/export", headers=headers).json()
            assert exported["profile"]["prefer_high_quality_protein"] is False
            audit = client.get("/api/me/audit-log", headers=headers).json()["events"]
            assert any(
                event["action"] == "settings.protein_priority_disabled" for event in audit
            )

            back_on = client.patch(
                "/api/me/preferences",
                headers=headers,
                json={"prefer_high_quality_protein": True},
            )
            assert back_on.json() == {"prefer_high_quality_protein": True}
            enabled = client.post(
                "/api/recipes/recommend",
                headers=headers,
                json={"limit": 3, "goal": "maintain"},
            ).json()["recommendations"]
            assert enabled[0]["recipe"]["title"] == "虾仁滑蛋"
            assert enabled[0]["protein_badge"] == "优质蛋白优先"
    finally:
        app.dependency_overrides.clear()


def test_ui_exposes_protein_preference_toggle_and_badges() -> None:
    html = (ROOT / "app" / "static" / "settings.html").read_text(encoding="utf-8")
    js = (ROOT / "app" / "static" / "settings.js").read_text(encoding="utf-8")
    chat = (ROOT / "app" / "static" / "chat.js").read_text(encoding="utf-8")
    progress = (ROOT / "app" / "static" / "progress.js").read_text(encoding="utf-8")
    assert 'id="preferHighQualityProteinToggle"' in html
    assert "/api/me/preferences" in js
    assert "protein_badge" in chat
    assert "protein_badge" in progress
