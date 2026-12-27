"""T-184：公开营养数据库（USDA FoodData Central）查询与回退边界。"""

from __future__ import annotations

from collections.abc import Generator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.database import get_session
from app.main import app
from app.services import food_data as food_data_service
from app.services import tools as tools_module
from app.services.tools import execute_tool

USDA_PAYLOAD = {
    "totalHits": 1,
    "foods": [
        {
            "fdcId": 174988,
            "description": "Croissants, apple",
            "dataType": "SR Legacy",
            "foodCategory": "Baked Products",
            "foodNutrients": [
                {"nutrientId": 1008, "value": 406.0},
                {"nutrientId": 1003, "value": 8.2},
                {"nutrientId": 1005, "value": 48.4},
                {"nutrientId": 1004, "value": 17.5},
            ],
        }
    ],
}


def test_search_food_data_parses_usda_nutrients() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["query"] = request.url.params.get("query", "")
        seen["dataType"] = request.url.params.get("dataType", "")
        seen["api_key"] = request.url.params.get("api_key", "")
        return httpx.Response(200, json=USDA_PAYLOAD)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = food_data_service.search_food_data(
            "apple", max_results=1, client=client, api_key="test-key"
        )
    assert seen == {
        "host": "api.nal.usda.gov",
        "path": "/fdc/v1/foods/search",
        "query": "apple",
        "dataType": "Foundation,SR Legacy",
        "api_key": "test-key",
    }
    assert result["engine"] == "usda_fdc"
    assert result["source"] == "USDA FoodData Central"
    assert result["count"] == 1
    row = result["results"][0]
    assert row["fdc_id"] == 174988
    assert row["name"] == "Croissants, apple"
    assert row["per_100g"] == {
        "energy_kcal": 406.0,
        "protein_g": 8.2,
        "carbohydrate_g": 48.4,
        "fat_g": 17.5,
    }
    assert "每100g" in row["snippet"]
    assert row["url"].endswith("/food-details/174988/foods")
    # Foundation Foods 有时用 Atwater 系列 nutrientId 返回 kcal，也要能识别。
    fallback = food_data_service._per_100g({
        "foodNutrients": [{
            "nutrientId": 2047,
            "nutrientName": "Energy (Atwater General Factors)",
            "unitName": "KCAL",
            "value": 52.0,
        }]
    })
    assert fallback["energy_kcal"] == 52.0


def test_search_food_data_errors_do_not_leak_key() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(boom)) as client:
        with pytest.raises(food_data_service.FoodDataError) as caught:
            food_data_service.search_food_data("apple", client=client, api_key="super-secret-key")
    assert "503" in str(caught.value)
    assert "super-secret-key" not in str(caught.value)

    with pytest.raises(food_data_service.FoodDataError, match="不能为空"):
        food_data_service.search_food_data("   ")


def test_food_data_route_and_tool_contract(monkeypatch) -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)

    def override_get_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app) as client:
            assert (
                client.get("/api/food-data/search", params={"query": "apple"}).status_code
                == 401
            )
            reg = client.post(
                "/api/auth/register", json={"username": "营养数据", "password": "secret123"}
            )
            headers = {"Authorization": "Bearer " + reg.json()["access_token"]}
            monkeypatch.setattr(
                food_data_service,
                "search_food_data",
                lambda query, max_results=5: {"query": query, "count": 0, "results": []},
            )
            ok = client.get(
                "/api/food-data/search", params={"query": "apple"}, headers=headers
            )
            assert ok.status_code == 200 and ok.json()["query"] == "apple"

            def fail(*args, **kwargs):
                raise food_data_service.FoodDataError("营养数据库暂不可用")

            monkeypatch.setattr(food_data_service, "search_food_data", fail)
            bad = client.get(
                "/api/food-data/search", params={"query": "apple"}, headers=headers
            )
            assert bad.status_code == 502
            assert "营养数据库暂不可用" in bad.json()["detail"]

            monkeypatch.setattr(
                tools_module,
                "_query_nutrition",
                lambda **kwargs: {"found": False},
            )
            wrapped = execute_tool(
                "lookup_nutrition",
                {"query": "apple"},
                current_user=None,
                session=None,
            )
            assert "营养数据库暂不可用" in wrapped["error"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
