"""运行指标与 LLM token 用量计数回归。"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.services.metrics import metrics


@pytest.fixture()
def api():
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
        yield client
    app.dependency_overrides.clear()


def test_metrics_requires_auth_and_records_requests(api) -> None:
    client = api
    metrics.reset()
    assert client.get("/api/metrics").status_code == 401
    response = client.post(
        "/api/auth/register", json={"username": "指标用户", "password": "secret123"}
    )
    assert response.status_code == 201
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    data = client.get("/api/metrics", headers=headers).json()
    assert data["scope"] == "process-local"
    assert data["requests"]["total"] >= 2
    assert "401" in data["requests"]["by_status"]
    assert data["requests"]["latency_ms"]["p50"] is not None


def test_metrics_accumulate_llm_usage() -> None:
    metrics.reset()
    metrics.record_llm_usage(
        "deepseek-flash",
        {
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "prompt_tokens_details": {"cached_tokens": 3},
        },
    )
    snap = metrics.snapshot()
    assert snap["llm"]["calls"] == 1
    assert snap["llm"]["prompt_tokens"] == 10
    assert snap["llm"]["completion_tokens"] == 5
    assert snap["llm"]["cached_prompt_tokens"] == 3
    assert snap["llm"]["by_model"]["deepseek-flash"] == 1
