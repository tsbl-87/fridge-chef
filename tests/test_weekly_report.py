"""T-145 周报：最近 7 天摄入/体重/营养汇总 + 记录不足 3 天提示。"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.database import get_session
from app.main import app
from app.models import MealLog, Recipe, User, WeightLog
from app.services import weekly_report as weekly_report_module
from data.seed import seed_recipes


@pytest.fixture()
def api() -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed_session:
        seed_recipes(seed_session)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str = "周报用户") -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def _meal(user_id: int, day: int, calories: int, protein: float, dish: str) -> MealLog:
    return MealLog(
        user_id=user_id,
        dish_name=dish,
        calories_kcal=calories,
        protein_g=protein,
        eaten_at=datetime(2026, 12, day, 12, 0, tzinfo=UTC),
    )


def test_weekly_report_aggregates_and_suggests(api) -> None:
    client, engine = api
    headers, user_id = _register(client)
    with Session(engine) as session:
        session.add_all(
            [
                _meal(user_id, 16, 500, 25, "番茄炒蛋"),
                _meal(user_id, 17, 500, 25, "番茄炒蛋"),
                _meal(user_id, 18, 600, 30, "鸡胸肉沙拉"),
                _meal(user_id, 19, 600, 30, "鸡胸肉沙拉"),
                # 窗口外（12-12）不计入
                _meal(user_id, 12, 9999, 999, "旧记录"),
                WeightLog(user_id=user_id, weight_kg=70.0, recorded_at=datetime(2026, 12, 14, 8, tzinfo=UTC)),
                WeightLog(user_id=user_id, weight_kg=69.4, recorded_at=datetime(2026, 12, 18, 8, tzinfo=UTC)),
            ]
        )
        session.commit()
    response = client.get("/api/fitness/report/weekly?date=2026-12-19", headers=headers)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["start_date"] == "2026-12-13"
    assert report["end_date"] == "2026-12-19"
    assert report["recorded_days"] == 4
    assert report["data_sufficient"] is True
    assert report["meals"]["count"] == 4
    assert report["meals"]["avg_calories_kcal"] == pytest.approx(550.0)
    assert report["meals"]["avg_protein_g"] == pytest.approx(27.5)
    assert len(report["meals"]["daily"]) == 7
    assert report["meals"]["daily"][-1]["meal_count"] == 1
    assert report["weight"]["records"] == 2
    assert report["weight"]["change_kg"] == pytest.approx(-0.6)
    assert report["weight"]["start_kg"] == 70.0
    assert report["top_dish"] == "番茄炒蛋"
    assert report["suggestions"] and report["suggestion"]
    assert "9999" not in response.text  # 窗口外记录不计


def test_weekly_report_low_recording_shows_not_enough_data(api) -> None:
    client, engine = api
    headers, user_id = _register(client, "周报少记录用户")
    with Session(engine) as session:
        session.add(_meal(user_id, 19, 500, 20, "只有一个记录"))
        session.commit()
    response = client.get("/api/fitness/report/weekly?date=2026-12-19", headers=headers)
    assert response.status_code == 200
    report = response.json()
    assert report["recorded_days"] == 1
    assert report["data_sufficient"] is False
    assert "数据不足" in report["suggestion"]
    assert report["weight"]["change_kg"] is None and report["top_dish"] == "只有一个记录"


def test_weekly_report_requires_login(api) -> None:
    client, _ = api
    assert client.get("/api/fitness/report/weekly").status_code == 401


def test_weekly_report_target_suggestion_branches(api, monkeypatch) -> None:
    client, engine = api
    headers, user_id = _register(client, "周报目标分支用户")
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    with Session(engine) as session:
        user = session.get(User, user_id)
        assert user is not None
        recipe = session.exec(select(Recipe)).first()
        assert recipe is not None and recipe.id is not None
        # 7 天中 4 天有记录，平均 2000 kcal / 40g 蛋白；其中一天只有 recipe_id（无 dish_name）。
        logs = [
            _meal(user_id, 16, 2000, 40, "菜谱"),
            _meal(user_id, 17, 2000, 40, "菜谱"),
            _meal(user_id, 18, 2000, 40, "菜谱"),
            MealLog(
                user_id=user_id,
                recipe_id=recipe.id,
                calories_kcal=2000,
                protein_g=40,
                eaten_at=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
            ),
            WeightLog(user_id=user_id, weight_kg=70.0, recorded_at=datetime(2026, 12, 14, 8, tzinfo=UTC)),
            WeightLog(user_id=user_id, weight_kg=69.2, recorded_at=datetime(2026, 12, 18, 8, tzinfo=UTC)),
        ]
        session.add_all(logs)
        session.commit()

        def build(targets: dict | None) -> dict:
            monkeypatch.setattr(weekly_report_module, "targets_for_user", lambda _u: targets)
            return weekly_report_module.build_weekly_report(
                session, user, end_day=date(2026, 12, 19)
            )

        high = build({"calorie_target_kcal": 1800.0, "protein_target_g": 100.0})
        assert "高于目标" in high["suggestion"] and "蛋白质" in high["suggestion"]
        assert "下降 0.8 kg" in high["suggestion"]
        assert high["top_dish"] == "菜谱" or high["top_dish"] == recipe.title

        low = build({"calorie_target_kcal": 5000.0, "protein_target_g": 10.0})
        assert "低于目标" in low["suggestion"]

        near = build({"calorie_target_kcal": 2000.0, "protein_target_g": 10.0})
        assert "接近目标" in near["suggestion"]

        no_target = build(None)
        assert "日均摄入" in no_target["suggestion"]
