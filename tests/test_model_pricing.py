"""T-134 按模型分别定价：AI_MODEL_PRICES_JSON 覆盖全局价，按模型出 token 与费用。"""

from __future__ import annotations

import json
import re
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings
from app.database import get_session
from app.main import app
from app.services.ai_usage import record_ai_usage, usage_summary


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


def _register(client: TestClient) -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": "模型计价用户", "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def _record(session: Session, user_id: int, model: str, prompt: int, completion: int) -> None:
    record_ai_usage(
        session,
        user_id=user_id,
        operation="chat",
        model=model,
        usage={"prompt_tokens": prompt, "completion_tokens": completion},
    )


def test_model_prices_override_global_and_unknown_falls_back(api, monkeypatch) -> None:
    _, engine = api
    monkeypatch.setattr(settings, "ai_input_price_per_million_cny", 2.0)
    monkeypatch.setattr(settings, "ai_output_price_per_million_cny", 8.0)
    monkeypatch.setattr(
        settings,
        "ai_model_prices_json",
        json.dumps(
            {
                "cheap": {"input": 1, "output": 2},
                "expensive": {"input": 4, "output": 16},
            }
        ),
    )
    with Session(engine) as session:
        _record(session, 1, "cheap", 500_000, 100_000)  # 0.5 + 0.2 = 0.7
        _record(session, 1, "expensive", 100_000, 50_000)  # 0.4 + 0.8 = 1.2
        _record(session, 1, "other", 100_000, 0)  # 回落全局：0.2
        summary = usage_summary(session, 1)

    daily = summary["daily"]
    assert daily["estimated_cost_cny"] == pytest.approx(2.1)
    by_model = {row["model"]: row for row in daily["by_model"]}
    assert set(by_model) == {"cheap", "expensive", "other"}
    assert by_model["cheap"]["estimated_cost_cny"] == pytest.approx(0.7)
    assert by_model["cheap"]["input_price_per_million_cny"] == 1.0
    assert by_model["cheap"]["used_tokens"] == 600_000
    assert by_model["expensive"]["estimated_cost_cny"] == pytest.approx(1.2)
    assert by_model["expensive"]["output_price_per_million_cny"] == 16.0
    assert by_model["other"]["estimated_cost_cny"] == pytest.approx(0.2)
    assert by_model["other"]["input_price_per_million_cny"] == 2.0
    # 按 used_tokens 倒序
    assert [row["model"] for row in daily["by_model"]] == ["cheap", "expensive", "other"]
    assert summary["monthly"]["estimated_cost_cny"] == pytest.approx(2.1)
    models = {row["model"]: row for row in summary["pricing"]["models"]}
    assert models["cheap"]["input_price_per_million_cny"] == 1.0
    assert summary["pricing"]["configured"] is True


def test_invalid_model_price_json_falls_back_to_global(api, monkeypatch) -> None:
    _, engine = api
    monkeypatch.setattr(settings, "ai_input_price_per_million_cny", 2.0)
    monkeypatch.setattr(settings, "ai_output_price_per_million_cny", 8.0)
    monkeypatch.setattr(settings, "ai_model_prices_json", "{not valid json")
    with Session(engine) as session:
        _record(session, 1, "m", 1_000_000, 0)
        summary = usage_summary(session, 1)
    assert summary["daily"]["estimated_cost_cny"] == pytest.approx(2.0)
    assert summary["pricing"]["models"] == []
    # 全局也没配价 + JSON 非法 → 0 且 configured=False
    monkeypatch.setattr(settings, "ai_input_price_per_million_cny", 0.0)
    monkeypatch.setattr(settings, "ai_output_price_per_million_cny", 0.0)
    with Session(engine) as session:
        summary = usage_summary(session, 1)
    assert summary["daily"]["estimated_cost_cny"] == 0.0
    assert summary["pricing"]["configured"] is False


def test_http_usage_and_prometheus_expose_by_model(api, monkeypatch) -> None:
    client, engine = api
    headers, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_input_price_per_million_cny", 0.0)
    monkeypatch.setattr(settings, "ai_output_price_per_million_cny", 0.0)
    monkeypatch.setattr(
        settings,
        "ai_model_prices_json",
        json.dumps({"cheap": {"input": 1, "output": 2}, "expensive": {"input": 4, "output": 16}}),
    )
    with Session(engine) as session:
        _record(session, user_id, "cheap", 300_000, 100_000)  # 0.3 + 0.2 = 0.5
        _record(session, user_id, "expensive", 50_000, 20_000)  # 0.2 + 0.32 = 0.52
        _record(session, user_id, "other", 20_000, 0)  # 全局 0 → 0
    body = client.get("/api/me/ai-usage", headers=headers).json()
    assert {row["model"] for row in body["daily"]["by_model"]} == {
        "cheap", "expensive", "other",
    }
    assert body["daily"]["estimated_cost_cny"] == pytest.approx(1.02)
    text = client.get("/api/metrics/prometheus", headers=headers).text
    assert re.search(
        r'^fridgechef_ai_model_tokens_total\{window="daily",model="cheap",kind="prompt",worker_id="[^"]+"\} 300000$',
        text,
        re.M,
    )
    assert re.search(
        r'^fridgechef_ai_model_estimated_cost_cny\{window="daily",model="expensive",worker_id="[^"]+"\} 0\.52$',
        text,
        re.M,
    )
    assert re.search(
        r'^fridgechef_ai_estimated_cost_cny_daily\{[^}]+\} 1\.02$', text, re.M
    )
