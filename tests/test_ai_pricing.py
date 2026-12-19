"""T-126：AI token 计价（按可配单价粗估 CNY；未配价时为 0 且 pricing.configured=False）。"""

from __future__ import annotations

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


def _register(client: TestClient, username: str = "计价用户") -> tuple[dict[str, str], int]:
    response = client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": "Bearer " + body["access_token"]}, int(body["user"]["id"])


def test_usage_summary_estimates_cost_from_config_prices(api, monkeypatch) -> None:
    _, engine = api
    monkeypatch.setattr(settings, "ai_input_price_per_million_cny", 2.0)
    monkeypatch.setattr(settings, "ai_output_price_per_million_cny", 8.0)
    with Session(engine) as session:
        record_ai_usage(
            session,
            user_id=1,
            operation="chat",
            model="m",
            usage={"prompt_tokens": 300_000, "completion_tokens": 100_000},
        )
        summary = usage_summary(session, 1)
    daily = summary["daily"]
    assert daily["used_tokens"] == 400_000
    assert daily["prompt_tokens"] == 300_000
    assert daily["completion_tokens"] == 100_000
    # 0.3M * 2 + 0.1M * 8 = 0.6 + 0.8 = 1.4 CNY
    assert daily["estimated_cost_cny"] == pytest.approx(1.4)
    assert summary["monthly"]["estimated_cost_cny"] == pytest.approx(1.4)
    assert summary["pricing"]["configured"] is True
    assert summary["pricing"]["currency"] == "CNY"
    assert summary["pricing"]["input_price_per_million_cny"] == 2.0


def test_unset_prices_are_zero_and_marked_unconfigured(api, monkeypatch) -> None:
    _, engine = api
    monkeypatch.setattr(settings, "ai_input_price_per_million_cny", 0.0)
    monkeypatch.setattr(settings, "ai_output_price_per_million_cny", 0.0)
    with Session(engine) as session:
        record_ai_usage(
            session, user_id=1, operation="chat", model="m",
            usage={"prompt_tokens": 1234, "completion_tokens": 4321},
        )
        summary = usage_summary(session, 1)
    assert summary["daily"]["estimated_cost_cny"] == 0.0
    assert summary["pricing"]["configured"] is False


def test_http_ai_usage_and_prometheus_include_cost(api, monkeypatch) -> None:
    client, engine = api
    headers, user_id = _register(client)
    monkeypatch.setattr(settings, "ai_input_price_per_million_cny", 4.0)
    monkeypatch.setattr(settings, "ai_output_price_per_million_cny", 16.0)
    with Session(engine) as session:
        record_ai_usage(
            session, user_id=user_id, operation="chat", model="m",
            usage={"prompt_tokens": 250_000, "completion_tokens": 50_000},
        )
    body = client.get("/api/me/ai-usage", headers=headers).json()
    # 0.25M * 4 + 0.05M * 16 = 1.0 + 0.8 = 1.8
    assert body["daily"]["estimated_cost_cny"] == pytest.approx(1.8)
    assert body["pricing"]["configured"] is True
    text = client.get("/api/metrics/prometheus", headers=headers).text
    assert re.search(
        r'^fridgechef_ai_estimated_cost_cny_daily\{[^}]+\} 1\.8$', text, re.M
    )
    assert re.search(
        r'^fridgechef_ai_estimated_cost_cny_monthly\{[^}]+\} 1\.8$', text, re.M
    )
    snap = client.get("/api/me/ai-usage", headers=headers).json()
    assert snap["monthly"]["estimated_cost_cny"] == pytest.approx(1.8)
