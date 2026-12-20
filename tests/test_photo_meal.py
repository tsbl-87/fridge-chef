"""T-65 拍照记餐：estimate 草稿不写库 → 确认写 photo meal（份量缩放）→ 非食物提示。"""

from __future__ import annotations

import json
from collections.abc import Generator
from io import BytesIO

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings
from app.database import get_session
from app.main import app
from app.routers import fitness as fitness_router
from app.services.llm import set_shared_http_client
from app.services.vision import MealEstimate, estimate_meal_from_image


@pytest.fixture()
def api() -> Generator:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as client:
        yield client, engine
    app.dependency_overrides.clear()


def _register(client: TestClient, username: str = "拍照记餐用户") -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _fake_estimate(monkeypatch, estimate: MealEstimate) -> None:
    async def fake(image_bytes: bytes, mime_type: str, *, on_usage=None):
        assert image_bytes and mime_type
        return estimate

    monkeypatch.setattr(fitness_router, "estimate_meal_from_image", fake)


def test_estimate_returns_draft_without_writing_then_confirm_and_scale(api, monkeypatch) -> None:
    client, _ = api
    headers = _register(client)
    _fake_estimate(
        monkeypatch,
        MealEstimate(
            dish_name="番茄炒蛋配米饭",
            portion="1 盘（约350g）",
            calories_kcal=520,
            protein_g=22,
            carbs_g=60,
            fat_g=20,
            confidence="medium",
        ),
    )
    buf = BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, format="JPEG")
    files = {"photo": ("plate.jpg", buf.getvalue(), "image/jpeg")}
    draft = client.post("/api/fitness/meals/estimate", headers=headers, files=files)
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["recognized"] is True
    assert body["dish_name"] == "番茄炒蛋配米饭"
    assert body["calories_kcal"] == 520 and body["protein_g"] == 22
    assert "误差未校准" in body["disclaimer"]
    # 估算阶段不写 meal_log
    assert client.get("/api/fitness/meals", headers=headers).json() == []

    # 确认 1 份 → source=photo, recipe_id=None
    first = client.post(
        "/api/fitness/meals",
        headers=headers,
        json={
            "estimated": {"dish_name": "番茄炒蛋配米饭", "calories_kcal": 520, "protein_g": 22},
            "meal_type": "lunch",
            "servings": 1,
        },
    )
    assert first.status_code == 201, first.text
    meal = first.json()
    assert meal["source"] == "photo" and meal["recipe_id"] is None
    assert meal["dish_name"] == "番茄炒蛋配米饭"
    assert meal["calories_kcal"] == 520 and meal["protein_g"] == 22

    # 改 0.5 份 → 热量/蛋白按比例缩放
    half = client.post(
        "/api/fitness/meals",
        headers=headers,
        json={
            "estimated": {"dish_name": "番茄炒蛋配米饭", "calories_kcal": 520, "protein_g": 22},
            "meal_type": "dinner",
            "servings": 0.5,
        },
    )
    assert half.status_code == 201
    assert half.json()["calories_kcal"] == 260 and half.json()["protein_g"] == 11


def test_non_food_photo_returns_notice_and_writes_nothing(api, monkeypatch) -> None:
    client, _ = api
    headers = _register(client, "拍照非食物用户")
    _fake_estimate(monkeypatch, MealEstimate(is_food=False))
    buf = BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, format="JPEG")
    response = client.post(
        "/api/fitness/meals/estimate",
        headers=headers,
        files={"photo": ("cat.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert response.status_code == 200
    assert response.json()["recognized"] is False
    assert response.json()["notice"] == "没认出食物，请重拍或手动输入"
    assert client.get("/api/fitness/meals", headers=headers).json() == []


def test_photo_validation_requires_auth_and_supported_type(api) -> None:
    client, _ = api
    headers = _register(client, "拍照校验用户")
    files = {"photo": ("a.txt", b"hello", "text/plain")}
    assert client.post("/api/fitness/meals/estimate", files=files).status_code == 401
    assert client.post("/api/fitness/meals/estimate", headers=headers, files=files).status_code == 415


def test_estimate_meal_vision_uses_shared_client_and_parses_usage(monkeypatch) -> None:
    monkeypatch.setattr(settings, "vision_api_key", "test-vision-key")
    monkeypatch.setattr(settings, "vision_model", "test-vision-model")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        body = json.loads(request.content)
        seen["model"] = body.get("model")
        seen["prompt"] = body["messages"][0]["content"][0]["text"]
        content = json.dumps(
            {
                "is_food": True,
                "dish_name": "番茄炒蛋",
                "portion": "1 盘（约350g）",
                "calories_kcal": 520,
                "protein_g": 22,
                "carbs_g": 60,
                "fat_g": 20,
                "confidence": "medium",
            },
            ensure_ascii=False,
        )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            },
        )

    shared = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    set_shared_http_client(shared)
    try:
        usage: list[dict] = []
        result = anyio.run(
            lambda: estimate_meal_from_image(
                b"fake-image", "image/png", on_usage=lambda _m, u: usage.append(u or {})
            )
        )
        assert result is not None and result.dish_name == "番茄炒蛋"
        assert result.calories_kcal == 520 and result.confidence == "medium"
        assert seen["auth"] == "Bearer test-vision-key"
        assert seen["model"] == "test-vision-model"
        assert "餐盘营养估算" in seen["prompt"]
        assert usage == [{"prompt_tokens": 5, "completion_tokens": 3}]
        assert shared.is_closed is False
    finally:
        set_shared_http_client(None)
        anyio.run(shared.aclose)


def test_estimate_meal_vision_failures_return_none(monkeypatch) -> None:
    monkeypatch.setattr(settings, "vision_api_key", "")
    assert anyio.run(lambda: estimate_meal_from_image(b"x", "image/png")) is None

    monkeypatch.setattr(settings, "vision_api_key", "test-vision-key")
    bad = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    set_shared_http_client(bad)
    try:
        assert anyio.run(lambda: estimate_meal_from_image(b"x", "image/png")) is None
    finally:
        set_shared_http_client(None)
        anyio.run(bad.aclose)
