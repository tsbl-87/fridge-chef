"""流式识图：元数据/正文解析与 SSE 事件契约。"""

from __future__ import annotations

import base64
import json
from collections.abc import Generator
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import app.routers.recipes as recipes_router
from app.database import get_session
from app.main import app
from app.services.vision import (
    DishRecognition,
    _clean_stream_recipe_body,
    _extract_stream_recipe_head,
)

_buf = BytesIO()
Image.new("RGB", (48, 48), "white").save(_buf, format="JPEG")
IMAGE_B64 = base64.b64encode(_buf.getvalue()).decode("ascii")


@pytest.fixture()
def ctx():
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
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _register(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"username": "流式识图", "password": "secret123"}
    )
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _events(text: str) -> list[dict]:
    events: list[dict] = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def test_extracts_stream_metadata_and_plain_body() -> None:
    content = (
        '```json\n{"is_food": true, "kind": "dish", "dish_name": "番茄炒蛋", '
        '"main_ingredients": ["番茄", "鸡蛋"]}\n```\n\n'
        "番茄炒蛋（西红柿炒鸡蛋）\n食材：番茄、鸡蛋\n"
    )
    parsed = _extract_stream_recipe_head(content)
    assert parsed is not None
    recognition, rest = parsed
    assert recognition.dish_name == "番茄炒蛋"
    assert recognition.main_ingredients == ["番茄", "鸡蛋"]
    assert _clean_stream_recipe_body(rest).startswith("番茄炒蛋")
    assert _extract_stream_recipe_head('{"is_food": true, ') is None


def test_stream_endpoint_sends_deltas_final_and_uses_answer_as_message(ctx, monkeypatch) -> None:
    client = ctx
    headers = _register(client)

    async def fake_stream(image_bytes: bytes, mime_type: str, **kwargs):
        callback = kwargs.get("on_usage")
        if callback:
            callback("test-vision", {"prompt_tokens": 12, "completion_tokens": 8})
        yield {"type": "delta", "text": "番茄炒蛋\n"}
        yield {"type": "delta", "text": "食材：番茄、鸡蛋"}
        yield {
            "type": "done",
            "recognition": DishRecognition(
                is_food=True, dish_name="番茄炒蛋", main_ingredients=["番茄", "鸡蛋"]
            ),
        }

    monkeypatch.setattr(recipes_router, "stream_recipe_from_image", fake_stream)
    assert client.post(
        "/api/recipes/recognize/stream", json={"image_base64": IMAGE_B64}
    ).status_code == 401
    response = client.post(
        "/api/recipes/recognize/stream",
        headers=headers,
        json={"image_base64": IMAGE_B64},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _events(response.text)
    assert events[0] == {"type": "delta", "text": "番茄炒蛋\n"}
    assert events[1] == {"type": "delta", "text": "食材：番茄、鸡蛋"}
    final = events[-1]
    assert final["type"] == "final"
    assert final["data"]["recognized"] is True
    assert final["data"]["message"] == "番茄炒蛋\n食材：番茄、鸡蛋"


def test_stream_endpoint_forwards_vision_error(ctx, monkeypatch) -> None:
    client = ctx
    headers = _register(client)

    async def fake_error(image_bytes: bytes, mime_type: str, **kwargs):
        yield {"type": "error", "message": "视觉识别服务暂时不可用，请稍后重试或直接输入食材。"}

    monkeypatch.setattr(recipes_router, "stream_recipe_from_image", fake_error)
    response = client.post(
        "/api/recipes/recognize/stream",
        headers=headers,
        json={"image_base64": IMAGE_B64},
    )
    events = _events(response.text)
    assert events == [{"type": "error", "message": "视觉识别服务暂时不可用，请稍后重试或直接输入食材。"}]
