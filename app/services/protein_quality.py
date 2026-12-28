"""优质蛋白主料识别与每份估算（数据驱动，课程演示口径）。

名单、每 100g 蛋白量与常见份量换算都放在 ``data/protein_quality.json``。
不把普通蔬菜的 ``protein_g`` 估算误当作优质蛋白来源。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.models import Recipe

DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "protein_quality.json"

_UNIT_ALIASES = {
    "克": "g",
    "千克": "kg",
    "公斤": "kg",
    "毫升": "ml",
    "升": "l",
}
_FULL_WIDTH_NUMBERS = str.maketrans("０１２３４５６７８９．", "0123456789.")


@dataclass(frozen=True)
class ProteinSourceHit:
    key: str
    label: str
    group: str
    ingredient: str
    estimated_grams: float | None
    estimated_protein_g: float
    quantified: bool


@dataclass(frozen=True)
class ProteinQuality:
    fit: float
    protein_g_per_serving: float
    sources: tuple[ProteinSourceHit, ...]


def _normalize(text: str) -> str:
    return "".join(str(text or "").lower().split())


@lru_cache(maxsize=1)
def _config() -> dict[str, Any]:
    raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    sources = raw.get("sources") or []
    if not isinstance(sources, list) or not sources:
        raise ValueError("protein_quality.json 缺少 sources")
    return raw


def _ingredient_names(recipe: Recipe) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for ingredient in recipe.ingredients or []:
        if isinstance(ingredient, dict):
            name = ingredient.get("name")
            amount = ingredient.get("amount", "")
            unit = ingredient.get("unit", "")
        else:
            name = getattr(ingredient, "name", None)
            amount = getattr(ingredient, "amount", "")
            unit = getattr(ingredient, "unit", "")
        if not name:
            continue
        normalized = _normalize(str(name))
        if normalized in seen:
            continue
        seen.add(normalized)
        out.append((str(name).strip(), str(amount or "").strip(), str(unit or "").strip()))
    return out


@lru_cache(maxsize=1024)
def _match_source(name: str) -> dict[str, Any] | None:
    normalized = _normalize(name)
    for source in _config()["sources"]:
        excludes = source.get("exclude_terms") or []
        if any(_normalize(term) in normalized for term in excludes):
            continue
        aliases = source.get("aliases") or []
        if any(_normalize(alias) in normalized for alias in aliases):
            return source
    return None


def _parse_amount(amount: str) -> float | None:
    text = str(amount or "").strip().translate(_FULL_WIDTH_NUMBERS).replace(" ", "")
    if not text:
        return None
    if text in {"半", "半份", "半个", "半块", "半袋"}:
        return 0.5
    fraction = re.fullmatch(r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", text)
    if fraction:
        denominator = float(fraction.group(2))
        return float(fraction.group(1)) / denominator if denominator else None
    # “1-2 个”这类区间取中值，避免把上限当实际用量。
    span = re.fullmatch(
        r"(\d+(?:\.\d+)?)(?:[-~～—至到])(\d+(?:\.\d+)?)",
        text,
    )
    if span:
        return (float(span.group(1)) + float(span.group(2))) / 2
    number = re.match(r"^(\d+(?:\.\d+)?)", text)
    return float(number.group(1)) if number else None


def _normalize_unit(unit: str) -> str:
    normalized = str(unit or "").strip().lower().replace(" ", "")
    return _UNIT_ALIASES.get(normalized, normalized)


def _estimate_grams(
    amount: str,
    unit: str,
    source: dict[str, Any],
) -> tuple[float | None, bool]:
    """返回 (估算克数, 是否由明确份量换算得到)。"""
    quantity = _parse_amount(amount)
    normalized_unit = _normalize_unit(unit)
    if quantity is None:
        return None, False
    if normalized_unit in {"", "g", "克"}:
        return quantity, False if normalized_unit == "" else True
    if normalized_unit == "kg":
        return quantity * 1000, True
    if normalized_unit == "l":
        return quantity * 1000, True
    if normalized_unit == "ml":
        density = float(source.get("density_g_per_ml", 1.0) or 1.0)
        return quantity * density, True
    per_unit = (source.get("grams_per_unit") or {}).get(normalized_unit)
    if per_unit is None:
        per_unit = (source.get("grams_per_unit") or {}).get(unit.strip())
    if per_unit is not None:
        return quantity * float(per_unit), True
    return None, False


def high_quality_protein_quality(recipe: Recipe) -> ProteinQuality:
    """按每份估算的优质蛋白克数给 0~1 的 fit；无任何优质主料时为 0。"""
    config = _config()
    target = float(config.get("target_per_serving_g") or 20.0)
    hits: list[ProteinSourceHit] = []
    for name, amount, unit in _ingredient_names(recipe):
        source = _match_source(name)
        if source is None:
            continue
        grams, quantified = _estimate_grams(amount, unit, source)
        if grams is None:
            grams = float(source.get("default_portion_grams") or 100.0)
        protein_g = grams * float(source.get("protein_per_100g") or 0.0) / 100.0
        hits.append(
            ProteinSourceHit(
                key=str(source["key"]),
                label=str(source["label"]),
                group=str(source["group"]),
                ingredient=name,
                estimated_grams=grams,
                estimated_protein_g=protein_g,
                quantified=quantified,
            )
        )
    # 同一本食材去重后保留一次，避免同义词重复累计。
    unique: dict[str, ProteinSourceHit] = {}
    for hit in hits:
        unique.setdefault(hit.key, hit)
    ordered = tuple(unique.values())
    servings = max(1, int(recipe.servings or 1))
    per_serving = sum(hit.estimated_protein_g for hit in ordered) / servings
    fit = min(1.0, max(0.0, per_serving / target)) if ordered else 0.0
    return ProteinQuality(fit=round(fit, 4), protein_g_per_serving=round(per_serving, 2), sources=ordered)


def high_quality_protein_sources(recipe: Recipe) -> list[str]:
    """返回命中的优质蛋白食材名称（保序）。"""
    return [hit.label for hit in high_quality_protein_quality(recipe).sources]


def high_quality_protein_fit(recipe: Recipe) -> float:
    """优质蛋白主料每份估算 0~1；数量与份量来自数据文件。"""
    return high_quality_protein_quality(recipe).fit
