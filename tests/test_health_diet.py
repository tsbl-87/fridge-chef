"""T-105 健康饮食：主题原则、收藏优先、适配筛选与医疗固定话术。"""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.services.health_diet import MEDICAL_REDLINE, screen_health_question
from data.seed import seed_recipes


@pytest.fixture()
def ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_recipes(session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as test_client:
        yield test_client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, name: str = "健康饮食测试") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": name, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _recipe_id(client: TestClient, headers: dict[str, str], title: str) -> int:
    rows = client.get("/api/recipes", headers=headers, params={"query": title}).json()
    return next(row["id"] for row in rows if row["title"] == title)


def test_health_plan_topics_and_filters(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    for focus in ("blood_sugar", "blood_fat", "blood_pressure", "stomach", "light", "fiber"):
        response = client.get("/api/health-diet/plan", headers=headers, params={"focus": focus, "limit": 10})
        assert response.status_code == 200, (focus, response.text)
        data = response.json()
        assert data["focus"] == focus
        assert data["principles"] and data["recommendations"]
        assert "不构成医疗诊断" in data["reminder"]
        assert all(row["reason"] for row in data["recommendations"])
        assert data["filter_note"]

    fatty = client.get("/api/health-diet/plan", headers=headers, params={"focus": "blood_fat", "limit": 10}).json()
    assert fatty["excluded_count"] > 0
    assert all((row["fat_g"] or 0) < 22 for row in fatty["recommendations"])

    sugary = client.get("/api/health-diet/plan", headers=headers, params={"focus": "blood_sugar", "limit": 10}).json()
    assert sugary["excluded_count"] > 0
    titles = {row["title"] for row in sugary["recommendations"]}
    assert "糖醋里脊" not in titles and "可乐鸡翅" not in titles

    invalid = client.get("/api/health-diet/plan", headers=headers, params={"focus": "nonsense"})
    assert invalid.status_code == 400


def test_favorite_dish_stays_first_for_health_focus(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    favorite_id = _recipe_id(client, headers, "清炒西兰花")
    assert client.post(
        f"/api/recipes/{favorite_id}/favorite", headers=headers, json={"favorite": True}
    ).status_code == 200
    data = client.get("/api/health-diet/plan", headers=headers, params={"focus": "light", "limit": 10}).json()
    assert data["recommendations"][0]["recipe_id"] == favorite_id
    assert data["recommendations"][0]["is_favorite"] is True
    assert data["recommendations"][0]["tier"] == "favorite"
    assert "收藏过" in data["recommendations"][0]["reason"]
    rank = {"favorite": 0, "similar": 1, "general": 2}
    tiers = [rank[row["tier"]] for row in data["recommendations"]]
    assert tiers == sorted(tiers)


def test_medical_redline_returns_exact_phrase_only(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    for question in (
        "我爸胸痛，能吃点什么？",
        "化疗期间怎么吃？",
        "二甲双胍和吃饭冲突怎么办？",
        "医生让我按处方饮食，今天吃什么？",
        "我在吃降压药，能推荐一道菜吗？",
    ):
        response = client.post(
            "/api/health-diet/advice", headers=headers, json={"question": question, "focus": "light"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["blocked"] is True
        assert data["message"] == MEDICAL_REDLINE
        assert data["recommendations"] == []
        assert data["principles"] == []


def test_chronic_condition_gets_general_advice_and_doctor_reminder(ctx) -> None:
    client, _ = ctx
    headers = _register(client)
    response = client.post(
        "/api/health-diet/advice",
        headers=headers,
        json={"question": "我有糖尿病，平时想控糖，有什么可以吃？"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["blocked"] is False
    assert data["focus"] == "blood_sugar"
    assert data["caution"] is True
    assert data["recommendations"]
    assert "遵医嘱" in data["message"] or "遵医嘱" in data["reminder"]
    assert "不构成医疗诊断" in data["reminder"]


def test_health_question_screening_and_prompt_phrase() -> None:
    assert screen_health_question("胸口疼、喘不上气")["blocked"] is True
    assert screen_health_question("最近想清淡一点")["blocked"] is False
    prompt = Path(__file__).resolve().parents[1].joinpath("app", "prompts", "system.md").read_text(
        encoding="utf-8"
    )
    assert MEDICAL_REDLINE in prompt
    assert "重症" in prompt and "处方饮食" in prompt
    assert "控糖" in prompt and "高纤维" in prompt
