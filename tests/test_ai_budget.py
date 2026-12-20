"""P1-1：AI token 用量账本 + 每用户日/月预算（80% 告警、100% 拒绝）回归。"""

from __future__ import annotations

import base64
import copy
import logging
from collections.abc import Generator
from datetime import UTC, datetime
from io import BytesIO

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import AIQuotaReservation, AIUsageRecord
from app.routers import recipes as recipes_router
from app.services import agent as agent_module
from app.services.ai_usage import (
    enforce_ai_token_budget,
    record_ai_usage,
    usage_summary,
)
from app.services.llm import ToolCall
from app.services.recipe_gen import RecipeDraft
from data.seed import seed_recipes

_buf = BytesIO()
Image.new("RGB", (64, 64), "white").save(_buf, format="JPEG")
IMAGE_B64 = base64.b64encode(_buf.getvalue()).decode("ascii")


class FakeStream:
    def __init__(self, texts=None, finish_reason="stop", usage=None):
        self.texts = texts or []
        self.finish_reason = finish_reason
        self.tool_calls: list[ToolCall] = []
        self.usage = usage

    async def __aiter__(self):
        for text in self.texts:
            yield text


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.model = "fake-deepseek"
        self.calls: list[list[dict]] = []
        self.closed = False

    def stream_chat(self, messages, tools=None, **options):
        self.calls.append(copy.deepcopy(messages))
        return self.responses.pop(0)

    async def aclose(self):
        self.closed = True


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


def _register(client: TestClient, username: str = "预算用户") -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def _add_usage(
    engine,
    user_id: int,
    *,
    prompt: int = 0,
    completion: int = 0,
    cached: int = 0,
    operation: str = "chat",
    created_at: datetime | None = None,
) -> None:
    usage = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "prompt_tokens_details": {"cached_tokens": cached},
    }
    with Session(engine) as session:
        row = record_ai_usage(
            session,
            user_id=user_id,
            operation=operation,
            model="deepseek-test",
            usage=usage,
        )
        assert row is not None
        if created_at is not None:
            row.created_at = created_at
            session.add(row)
            session.commit()


def _draft() -> dict:
    return {
        "title": "番茄鸡蛋测试菜",
        "description": "候选食材做的一份测试菜",
        "ingredients": [
            {"name": "鸡蛋", "amount": "2", "unit": "个"},
            {"name": "番茄", "amount": "1", "unit": "个"},
        ],
        "steps": ["鸡蛋打散。", "番茄切块。", "一起炒熟。"],
        "time_minutes": 15,
        "difficulty": "easy",
        "servings": 2,
        "calories_kcal": 280,
        "protein_g": 16,
        "carbs_g": 12,
        "fat_g": 18,
        "goal_tags": ["maintain"],
    }


def test_record_usage_summary_and_warning_threshold(ctx, monkeypatch) -> None:
    client, engine = ctx
    _, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 1000)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 10_000)

    with Session(engine) as session:
        assert record_ai_usage(
            session, user_id=user_id, operation="chat", model="m", usage=None
        ) is None
        row = record_ai_usage(
            session,
            user_id=user_id,
            operation="chat",
            model="deepseek-test",
            usage={
                "prompt_tokens": 300,
                "completion_tokens": 100,
                "prompt_cache_hit_tokens": 50,
            },
        )
        assert row is not None
        assert (row.prompt_tokens, row.completion_tokens, row.cached_prompt_tokens) == (
            300,
            100,
            50,
        )
        assert row.total_tokens == 400
        first = usage_summary(session, user_id)
        assert first["scope"] == "persistent"
        assert first["daily"]["used_tokens"] == 400
        assert first["daily"]["percent_used"] == 40.0
        assert first["daily"]["warning"] is False
        assert first["daily"]["exceeded"] is False
        assert first["daily"]["remaining_tokens"] == 600

    _add_usage(engine, user_id, prompt=500, completion=0)
    with Session(engine) as session:
        second = usage_summary(session, user_id)
    assert second["daily"]["used_tokens"] == 900
    assert second["daily"]["warning"] is True
    assert second["daily"]["exceeded"] is False
    assert second["monthly"]["used_tokens"] == 900
    assert second["warning"] is True
    assert any("80%" in item for item in second["warnings"])

    # 另一个用户的用量统计不受影响：按用户隔离。
    headers, _ = _register(client, "预算用户2")
    body = client.get("/api/me/ai-usage", headers=headers).json()
    assert body["daily"]["used_tokens"] == 0
    assert body["warning"] is False
    snapshot = client.get("/api/metrics", headers=headers).json()
    assert snapshot["ai_budget"]["daily"]["used_tokens"] == 0


def test_http_ai_usage_and_metrics_include_budget(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 1000)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 10_000)
    _add_usage(engine, user_id, prompt=700, completion=200)

    body = client.get("/api/me/ai-usage", headers=headers).json()
    assert body["daily"]["used_tokens"] == 900
    assert body["daily"]["percent_used"] == 90.0
    assert body["warning"] is True
    snapshot = client.get("/api/metrics", headers=headers).json()
    assert snapshot["scope"] == "process-local"
    assert snapshot["ai_budget"]["daily"]["used_tokens"] == 900
    assert snapshot["ai_budget"]["daily"]["warning"] is True


def test_daily_budget_exhausted_blocks_ai_endpoints(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 100)
    _add_usage(engine, user_id, prompt=60, completion=40)

    chat = client.post("/api/chat", headers=headers, json={"message": "你好"})
    assert chat.status_code == 429
    assert "今日" in chat.json()["detail"]
    assert int(chat.headers["Retry-After"]) >= 1

    generated = client.post(
        "/api/recipes/generate", headers=headers, json={"ingredients": ["鸡蛋"]}
    )
    assert generated.status_code == 429

    recognized = client.post(
        "/api/recipes/recognize", headers=headers, json={"image_base64": IMAGE_B64}
    )
    assert recognized.status_code == 429


def test_monthly_budget_exhausted_even_when_daily_has_room(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 10_000)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 100)
    now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    _add_usage(
        engine,
        user_id,
        prompt=100,
        created_at=datetime(2026, 12, 2, 8, 0, tzinfo=UTC),
    )
    with Session(engine) as session:
        summary = usage_summary(session, user_id, now=now)
        assert summary["daily"]["used_tokens"] == 0
        assert summary["monthly"]["used_tokens"] == 100
        assert summary["monthly"]["exceeded"] is True
        with pytest.raises(HTTPException) as excinfo:
            enforce_ai_token_budget(session, user_id, now=now)
    assert excinfo.value.status_code == 429
    assert "本月" in excinfo.value.detail
    assert int(excinfo.value.headers["Retry-After"]) > 0


def test_daily_and_monthly_windows_exclude_old_records(ctx, monkeypatch) -> None:
    client, engine = ctx
    _, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 1000)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 5000)
    now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    _add_usage(
        engine,
        user_id,
        prompt=40,
        created_at=datetime(2026, 12, 19, 0, 30, tzinfo=UTC),
    )
    _add_usage(
        engine,
        user_id,
        prompt=300,
        created_at=datetime(2026, 12, 18, 23, 59, tzinfo=UTC),
    )
    _add_usage(
        engine,
        user_id,
        prompt=500,
        created_at=datetime(2026, 11, 30, 23, 59, tzinfo=UTC),
    )
    with Session(engine) as session:
        summary = usage_summary(session, user_id, now=now)
    assert summary["daily"]["used_tokens"] == 40
    assert summary["monthly"]["used_tokens"] == 340
    assert summary["daily"]["resets_at"].startswith("2026-12-20T00:00:00")
    assert summary["monthly"]["resets_at"].startswith("2027-01-01T00:00:00")


def test_zero_token_limits_mean_unlimited(ctx, monkeypatch) -> None:
    client, engine = ctx
    _, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 0)
    monkeypatch.setattr(settings, "ai_monthly_token_limit", 0)
    _add_usage(engine, user_id, prompt=1_000_000, completion=1_000_000)
    with Session(engine) as session:
        summary = usage_summary(session, user_id)
        assert summary["daily"]["percent_used"] is None
        assert summary["daily"]["warning"] is False
        assert summary["monthly"]["exceeded"] is False
        assert enforce_ai_token_budget(session, user_id)["warning"] is False


def test_budget_warning_is_logged(ctx, monkeypatch, caplog) -> None:
    client, engine = ctx
    _, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_daily_token_limit", 1000)
    _add_usage(engine, user_id, prompt=800)
    with caplog.at_level(logging.WARNING, logger="app.services.ai_usage"), Session(engine) as session:
        summary = enforce_ai_token_budget(session, user_id)
    assert summary["warning"] is True
    assert any("AI token 预算告警" in record.getMessage() for record in caplog.records)


def test_chat_records_usage_into_ledger(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client)
    fake = FakeLLM([
        FakeStream(
            ["你好。"],
            "stop",
            usage={"prompt_tokens": 33, "completion_tokens": 11, "prompt_cache_hit_tokens": 2},
        )
    ])
    monkeypatch.setattr(agent_module, "LLMClient", lambda: fake)
    response = client.post("/api/chat", headers=headers, json={"message": "你好"})
    assert response.status_code == 200
    assert '"type": "final"' in response.text
    with Session(engine) as session:
        rows = session.exec(select(AIUsageRecord)).all()
        assert session.exec(select(AIQuotaReservation)).all() == []
    assert len(rows) == 1
    row = rows[0]
    assert row.user_id == user_id
    assert row.operation == "chat"
    assert row.model == "fake-deepseek"
    assert (row.prompt_tokens, row.completion_tokens, row.cached_prompt_tokens) == (33, 11, 2)
    assert row.total_tokens == 44


def test_recipe_generate_and_vision_record_usage(ctx, monkeypatch) -> None:
    client, engine = ctx
    headers, user_id = _register(client)

    async def fake_generate(**kwargs):
        on_usage = kwargs["on_usage"]
        on_usage("deepseek-test", {"prompt_tokens": 30, "completion_tokens": 20})
        return RecipeDraft.model_validate(_draft())

    monkeypatch.setattr(recipes_router, "generate_recipe_draft", fake_generate)
    monkeypatch.setattr(recipes_router, "search_recipe_references", lambda **_kwargs: [])
    generated = client.post(
        "/api/recipes/generate", headers=headers, json={"ingredients": ["鸡蛋"]}
    )
    assert generated.status_code == 200

    async def fake_recognize(image_bytes: bytes, mime_type: str, **kwargs):
        on_usage = kwargs["on_usage"]
        on_usage("vision-test", {"prompt_tokens": 12, "completion_tokens": 8})
        from app.services.vision import DishRecognition

        return DishRecognition(
            is_food=True, kind="dish", dish_name="番茄炒蛋", main_ingredients=["番茄", "鸡蛋"]
        )

    monkeypatch.setattr(recipes_router, "recognize_dish", fake_recognize)
    recognized = client.post(
        "/api/recipes/recognize", headers=headers, json={"image_base64": IMAGE_B64}
    )
    assert recognized.status_code == 200

    with Session(engine) as session:
        rows = session.exec(select(AIUsageRecord).order_by(AIUsageRecord.id)).all()
        assert session.exec(select(AIQuotaReservation)).all() == []
    assert [(row.operation, row.total_tokens) for row in rows] == [
        ("recipe_generate", 50),
        ("vision", 20),
    ]
    assert all(row.user_id == user_id for row in rows)


def test_export_and_delete_account_include_usage_ledger(ctx) -> None:
    client, engine = ctx
    headers, user_id = _register(client)
    _add_usage(engine, user_id, prompt=20, completion=10)

    exported = client.get("/api/me/export", headers=headers)
    assert exported.status_code == 200
    assert len(exported.json()["ai_usage"]) == 1
    assert exported.json()["ai_usage"][0]["total_tokens"] == 30

    deleted = client.request(
        "DELETE", "/api/me", headers=headers, json={"password": "secret123"}
    )
    assert deleted.status_code == 204
    with Session(engine) as session:
        assert session.exec(select(AIUsageRecord)).all() == []
