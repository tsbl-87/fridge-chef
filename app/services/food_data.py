"""公开营养成分数据库查询（USDA FoodData Central）。

营养/食材成分查询走这里，而不是抓网页。只取 Foundation / SR Legacy 的每 100g
营养值；查询失败或无命中由调用方回退本地菜谱 / 通用网页搜索。API Key 只放请求
参数，错误信息不回显 URL，避免把 key 写进日志或响应。
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import settings
from app.services.web import get_shared_web_client

USDA_FDC_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
USDA_DATA_TYPES = "Foundation,SR Legacy"
SOURCE = "USDA FoodData Central"

# USDA nutrientId：1008 Energy(kcal), 1003 Protein(g), 1005 Carbohydrate(g), 1004 Total lipid(fat,g)
_NUTRIENT_IDS = {
    1008: "energy_kcal",
    1003: "protein_g",
    1005: "carbohydrate_g",
    1004: "fat_g",
}


class FoodDataError(Exception):
    """公开营养数据库暂时不可用或查询失败。"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, 2)


def _per_100g(food: dict[str, Any]) -> dict[str, float | None]:
    nutrients: dict[str, float | None] = {key: None for key in _NUTRIENT_IDS.values()}
    rows = food.get("foodNutrients")
    if not isinstance(rows, list):
        return nutrients
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_id = row.get("nutrientId")
        if not isinstance(raw_id, (int, str)):
            continue
        try:
            nutrient_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        key = _NUTRIENT_IDS.get(nutrient_id)
        if key is None:
            nutrient_name = str(row.get("nutrientName") or "").strip().lower()
            unit = str(row.get("unitName") or "").strip().lower()
            if nutrient_name.startswith("energy") and unit == "kcal":
                # Foundation Foods 也可能以 Energy (Atwater ...) 等 ID 返回 kcal。
                key = "energy_kcal"
        if key is None or nutrients[key] is not None:
            continue
        raw = row.get("value")
        if raw is None:
            raw = row.get("amount")
        number = _number(raw)
        if number is not None:
            nutrients[key] = number
    return nutrients


def _snippet(nutrients: dict[str, float | None], data_type: str) -> str:
    parts: list[str] = []
    if nutrients.get("energy_kcal") is not None:
        parts.append(f"能量 {nutrients['energy_kcal']:g} kcal")
    if nutrients.get("protein_g") is not None:
        parts.append(f"蛋白质 {nutrients['protein_g']:g} g")
    if nutrients.get("carbohydrate_g") is not None:
        parts.append(f"碳水 {nutrients['carbohydrate_g']:g} g")
    if nutrients.get("fat_g") is not None:
        parts.append(f"脂肪 {nutrients['fat_g']:g} g")
    lead = f"每100g（USDA {data_type or SOURCE}）"
    return lead + "：" + "，".join(parts) if parts else lead + "：未返回宏量营养值"


def _parse_results(payload: Any, limit: int) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    foods = payload.get("foods")
    if not isinstance(foods, list):
        return []
    results: list[dict[str, Any]] = []
    seen: set[int] = set()
    for food in foods:
        if not isinstance(food, dict):
            continue
        raw_id = food.get("fdcId")
        if not isinstance(raw_id, (int, str)):
            continue
        try:
            fdc_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if fdc_id in seen:
            continue
        name = str(food.get("description") or "").strip()
        if not name:
            continue
        seen.add(fdc_id)
        nutrients = _per_100g(food)
        data_type = str(food.get("dataType") or "").strip()
        results.append({
            "fdc_id": fdc_id,
            "name": name[:180],
            "data_type": data_type,
            "category": str(food.get("foodCategory") or "").strip(),
            "brand": str(food.get("brandOwner") or food.get("brandName") or "").strip(),
            "per_100g": nutrients,
            "url": f"https://fdc.nal.usda.gov/food-details/{fdc_id}/foods",
            "snippet": _snippet(nutrients, data_type),
        })
        if len(results) >= limit:
            break
    return results


def search_food_data(
    query: str,
    max_results: int = 5,
    *,
    client: httpx.Client | None = None,
    timeout: float | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """查 USDA FoodData Central 的食物成分；返回标准化每 100g 结果和来源链接。"""
    q = (query or "").strip()
    if not q:
        raise FoodDataError("营养数据库查询词不能为空")
    if len(q) > 200:
        raise FoodDataError("营养数据库查询词太长（最多 200 字）")
    limit = max(1, min(int(max_results or 5), 10))
    key = (api_key if api_key is not None else settings.usda_fdc_api_key).strip()
    if not key:
        raise FoodDataError("未配置 USDA_FDC_API_KEY，暂时不能查询公开营养数据库")

    close_client = False
    cli = client if client is not None else get_shared_web_client()
    if cli is None:
        cli = httpx.Client(timeout=timeout or settings.food_data_timeout_seconds)
        close_client = True
    try:
        response = cli.get(
            USDA_FDC_SEARCH_URL,
            params={
                "api_key": key,
                "query": q,
                "pageSize": limit,
                "dataType": USDA_DATA_TYPES,
            },
            headers={"Accept": "application/json"},
            timeout=timeout or settings.food_data_timeout_seconds,
            follow_redirects=True,
        )
        if response.status_code != 200:
            raise FoodDataError(f"营养数据库返回 HTTP {response.status_code}")
        payload = response.json()
    except FoodDataError:
        raise
    except httpx.HTTPError:
        # 不把含 api_key 的请求 URL 暴露给用户或日志。
        raise FoodDataError("营养数据库暂时连不上，请稍后再试") from None
    except ValueError:
        raise FoodDataError("营养数据库返回了无法解析的数据") from None
    finally:
        if close_client:
            cli.close()

    results = _parse_results(payload, limit)
    return {
        "query": q,
        "engine": "usda_fdc",
        "source": SOURCE,
        "fetched_at": _now_iso(),
        "count": len(results),
        "results": results,
        "note": "USDA FoodData Central 的每 100g 成分估算；只能作为营养参考，不替代专业意见。",
    }
