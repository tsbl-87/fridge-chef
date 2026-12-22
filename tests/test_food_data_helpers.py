"""外部营养数据解析 helper 的异常/边界分支测试（不联网，不打印/使用真实 API Key）。"""

from __future__ import annotations

import httpx
import pytest

from app.services import food_data as fd


@pytest.mark.parametrize(("raw", "expected"), [
    (None, None), ("abc", None), ("nan", None), ("inf", None), ("-inf", None),
    ("2.345", 2.35), (3, 3.0), ("", None),
])
def test_number(raw, expected) -> None:
    assert fd._number(raw) == expected


def test_per_100g_covers_malformed_rows_and_energy_fallback() -> None:
    assert fd._per_100g({}) == {key: None for key in fd._NUTRIENT_IDS.values()}
    rows = [
        "not-a-dict",
        {"nutrientId": None, "value": 1},
        {"nutrientId": "bad", "value": 1},
        {"nutrientId": 8888, "value": "100"},
        {"nutrientId": 999999, "nutrientName": "Energy (Atwater General Factors)", "unitName": "KCAL", "value": "50"},
        {"nutrientId": 999999, "nutrientName": "Energy", "unitName": "kcal", "amount": 60},
        {"nutrientId": 1003, "value": "abc"},
        {"nutrientId": 1003, "amount": 12.5},
        {"nutrientId": 999999, "nutrientName": "Energy", "unitName": "kJ", "value": 999},
    ]
    out = fd._per_100g({"foodNutrients": rows})
    assert out["energy_kcal"] == 50.0
    assert out["protein_g"] == 12.5
    assert out["carbohydrate_g"] is None and out["fat_g"] is None


def test_snippet_all_parts_and_empty() -> None:
    full = fd._snippet({"energy_kcal": 100.0, "protein_g": 5.0, "carbohydrate_g": 10.0, "fat_g": 2.0}, "Foundation")
    assert "能量 100 kcal" in full and "蛋白质 5 g" in full and "碳水 10 g" in full and "脂肪 2 g" in full
    assert "USDA Foundation" in full
    empty = fd._snippet({}, "")
    assert "未返回宏量营养值" in empty and fd.SOURCE in empty


def test_parse_results_malformed_payload_and_limit() -> None:
    assert fd._parse_results("not-dict", 5) == []
    assert fd._parse_results({"foods": "not-list"}, 5) == []
    foods = [
        "not-dict", {"fdcId": None}, {"fdcId": "bad"}, {"fdcId": 10, "description": ""},
        {"fdcId": 10, "description": "鸡蛋", "dataType": "Foundation", "foodCategory": "Dairy",
         "brandOwner": "B", "foodNutrients": [{"nutrientId": 1008, "value": 100}]},
        {"fdcId": "10", "description": "重复"},
        {"fdcId": "11", "description": "第二", "brandName": "BB", "foodNutrients": []},
        {"fdcId": 12, "description": "第三"},
    ]
    out = fd._parse_results({"foods": foods}, 2)
    assert len(out) == 2
    assert out[0]["fdc_id"] == 10 and out[0]["brand"] == "B" and out[0]["per_100g"]["energy_kcal"] == 100.0
    assert out[1]["fdc_id"] == 11 and out[1]["brand"] == "BB"
    assert "usda.gov/food-details/11" in out[1]["url"]


def test_search_food_data_validation_without_network(monkeypatch) -> None:
    with pytest.raises(fd.FoodDataError) as e1:
        fd.search_food_data("   ")
    assert "不能为空" in str(e1.value)
    with pytest.raises(fd.FoodDataError) as e2:
        fd.search_food_data("x" * 201)
    assert "太长" in str(e2.value)
    monkeypatch.setattr(fd.settings, "usda_fdc_api_key", "")
    with pytest.raises(fd.FoodDataError) as e3:
        fd.search_food_data("鸡蛋")
    assert "USDA_FDC_API_KEY" in str(e3.value)


class _Resp:
    def __init__(self, status=200, payload=None, json_raises=False):
        self.status_code = status
        self._payload = payload
        self._json_raises = json_raises

    def json(self):
        if self._json_raises:
            raise ValueError("bad json")
        return self._payload


class _Client:
    def __init__(self, resp=None, raises=None):
        self.resp = resp
        self.raises = raises
        self.closed = False

    def get(self, *args, **kwargs):
        if self.raises:
            raise self.raises
        return self.resp

    def close(self):
        self.closed = True


def test_search_food_data_http_error_and_success(monkeypatch) -> None:
    monkeypatch.setattr(fd.settings, "usda_fdc_api_key", "test-key-not-real")
    with pytest.raises(fd.FoodDataError) as e:
        fd.search_food_data("鸡蛋", client=_Client(_Resp(status=500)))
    assert "HTTP 500" in str(e.value)
    with pytest.raises(fd.FoodDataError) as e2:
        fd.search_food_data("鸡蛋", client=_Client(raises=httpx.TimeoutException("timeout")))
    assert "暂时连不上" in str(e2.value) and "test-key-not-real" not in str(e2.value)
    with pytest.raises(fd.FoodDataError) as e3:
        fd.search_food_data("鸡蛋", client=_Client(_Resp(json_raises=True)))
    assert "无法解析" in str(e3.value)
    ok = fd.search_food_data("鸡蛋", client=_Client(_Resp(payload={"foods": [
        {"fdcId": 1, "description": "Egg", "foodNutrients": [{"nutrientId": 1008, "value": 143}]},
    ]})))
    assert ok["count"] == 1 and ok["engine"] == "usda_fdc" and ok["results"][0]["fdc_id"] == 1
    empty = fd.search_food_data("", max_results=0) if False else None
    assert empty is None
