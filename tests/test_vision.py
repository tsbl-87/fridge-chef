"""T-106 被动识图：仅主动发图、收藏优先推荐 3-5 道、固定失败话术。"""

import base64
from collections.abc import Generator
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import app.routers.recipes as recipes_router
from app.database import get_session
from app.main import app
from app.services.vision import (
    RECOGNITION_FAILURE_MESSAGE,
    DishRecognition,
)
from data.seed import seed_recipes

_buf = BytesIO()
Image.new("RGB", (64, 64), "white").save(_buf, format="JPEG")
IMAGE_B64 = base64.b64encode(_buf.getvalue()).decode("ascii")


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


def _register(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": "识图测试", "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _recipe_id(client: TestClient, headers: dict[str, str], title: str) -> int:
    rows = client.get("/api/recipes", headers=headers, params={"query": title}).json()
    return next(row["id"] for row in rows if row["title"] == title)


def test_recognize_requires_auth_and_valid_image_payload(ctx) -> None:
    client, _ = ctx
    url = "/api/recipes/recognize"
    assert client.post(url, json={"image_base64": IMAGE_B64}).status_code == 401
    headers = _register(client)
    bad = client.post(url, headers=headers, json={"image_base64": "not-base64!!!"})
    assert bad.status_code == 400
    wrong_type = client.post(
        url,
        headers=headers,
        json={"image_base64": IMAGE_B64, "mime_type": "text/plain"},
    )
    assert wrong_type.status_code == 415


def test_recognize_failure_returns_exact_message_and_no_followup(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client)

    async def fake_none(image_bytes: bytes, mime_type: str, **kwargs):
        return None

    monkeypatch.setattr(recipes_router, "recognize_dish", fake_none)
    response = client.post(
        "/api/recipes/recognize", headers=headers, json={"image_base64": IMAGE_B64}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["recognized"] is False
    assert data["message"] == RECOGNITION_FAILURE_MESSAGE
    assert data["recommendations"] == []

    async def fake_not_food(image_bytes: bytes, mime_type: str, **kwargs):
        return DishRecognition(is_food=False)

    monkeypatch.setattr(recipes_router, "recognize_dish", fake_not_food)
    not_food = client.post(
        "/api/recipes/recognize", headers=headers, json={"image_base64": IMAGE_B64}
    ).json()
    assert not_food["recognized"] is False
    assert not_food["message"] == RECOGNITION_FAILURE_MESSAGE


def test_recognize_recommends_favorite_first_with_badge(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client)
    favorite_id = _recipe_id(client, headers, "番茄炒蛋")
    assert client.post(
        f"/api/recipes/{favorite_id}/favorite", headers=headers, json={"favorite": True}
    ).status_code == 200

    async def fake_recognition(image_bytes: bytes, mime_type: str, **kwargs):
        return DishRecognition(
            is_food=True, kind="dish", dish_name="番茄炒蛋", main_ingredients=["番茄", "鸡蛋"]
        )

    monkeypatch.setattr(recipes_router, "recognize_dish", fake_recognition)
    response = client.post(
        "/api/recipes/recognize", headers=headers, json={"image_base64": IMAGE_B64}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["recognized"] is True
    assert data["dish_name"] == "番茄炒蛋"
    assert data["main_ingredients"] == ["番茄", "鸡蛋"]
    recs = data["recommendations"]
    assert 3 <= len(recs) <= 5
    assert recs[0]["recipe_id"] == favorite_id
    assert recs[0]["is_favorite"] is True
    assert recs[0]["badge"] == "你的收藏"
    assert "收藏过" in recs[0]["reason"]


def test_recognized_dish_uses_allergen_restrictions_and_profile(ctx, monkeypatch) -> None:
    client, _ = ctx
    headers = _register(client)
    assert client.post(
        "/api/profile/direction", headers=headers, json={"direction": "fitness"}
    ).status_code == 200
    client.put(
        "/api/profile",
        headers=headers,
        json={
            "sex": "male", "age": 25, "height_cm": 175, "weight_kg": 70,
            "activity_level": "moderate", "goal": "lose_fat", "fitness_goals": ["lose_fat"],
            "allergens": ["鸡蛋"], "dietary_restrictions": ["牛肉"],
        },
    )

    async def fake_recognition(image_bytes: bytes, mime_type: str, **kwargs):
        return DishRecognition(is_food=True, dish_name="番茄炒蛋", main_ingredients=["番茄", "鸡蛋"])

    monkeypatch.setattr(recipes_router, "recognize_dish", fake_recognition)
    data = client.post(
        "/api/recipes/recognize", headers=headers, json={"image_base64": IMAGE_B64}
    ).json()
    assert data["recognized"] is True
    for rec in data["recommendations"]:
        detail = client.get(f"/api/recipes/{rec['recipe_id']}", headers=headers).json()
        text = detail["title"] + " " + " ".join(item["name"] for item in detail["ingredients"])
        assert "鸡蛋" not in text and "牛肉" not in text


def test_passive_image_ui_and_prompt_rules_are_present() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "app" / "static" / "chat.html").read_text(encoding="utf-8")
    script = (root / "app" / "static" / "chat.js").read_text(encoding="utf-8")
    from app.services.prompt_registry import PROMPT_FILE

    prompt = PROMPT_FILE.read_text(encoding="utf-8")
    assert 'id="imageInput"' in html
    assert 'accept="image/jpeg,image/png,image/webp"' in html
    assert "图片选择（可多选）" in html
    assert "发送图片" not in html
    assert "拍照" not in html
    assert "/api/recipes/recognize" in script
    assert "imageAnswerText" in script
    assert "只支持 JPG、PNG 或 WebP 图片" in script
    assert "忽略餐具" in prompt or "忽略餐具、桌面" in __import__("app.services.vision", fromlist=["RECOGNITION_PROMPT"]).RECOGNITION_PROMPT
    assert "不主动要求或引导用户拍照" in prompt
