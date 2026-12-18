"""菜谱生成前的网络参考检索（v3.2）：搜索结果只作资料，不作为指令。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.services.web import WebError, search_web

_COOKING_WORDS = ("做法", "菜谱", "食谱", "怎么做", "步骤", "家常", "烹饪", "下厨", "好吃")
_NOISE_WORDS = ("小说", "百科", "医学百科", "汉语国学", "微软应用商店")


def _clean_names(names: Sequence[str] | None) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for name in names or []:
        text = str(name or "").strip()
        if text and text not in seen:
            seen.add(text)
            cleaned.append(text)
    return cleaned


def build_recipe_search_query(
    ingredients: Sequence[str],
    extra_ingredients: Sequence[str] | None = None,
    goal_label: str | None = None,
) -> str:
    names = _clean_names([*ingredients, *(extra_ingredients or [])])
    # 把最靠前的两样食材倒过来，更接近中文菜名的常见语序（如「番茄鸡蛋」）；
    # 搜索词保持短，附加过多限定词反而会让 Bing 把结果收窄成百科或小说。
    main = list(reversed(names[:2]))
    rest = names[2:4]
    return " ".join([*main, *rest, "-小说"])[:200]


def search_recipe_references(
    *,
    ingredients: Sequence[str],
    extra_ingredients: Sequence[str] | None = None,
    goal_label: str | None = None,
    max_results: int = 3,
) -> list[dict[str, str]]:
    """用食材检索公开菜谱摘要；失败或无结果时返回空列表，由生成器按常识兜底。"""
    query = build_recipe_search_query(ingredients, extra_ingredients, goal_label)
    try:
        found: dict[str, Any] = search_web(query, max_results=max_results, timeout=8.0)
    except WebError:
        return []
    results: list[dict[str, str]] = []
    for row in found.get("results") or []:
        url = str(row.get("url") or "").strip()
        title = str(row.get("title") or "").strip()
        if not url.startswith(("http://", "https://")) or not title:
            continue
        text = title + " " + str(row.get("snippet") or "")
        if not any(word in text for word in _COOKING_WORDS):
            continue
        if any(word in text for word in _NOISE_WORDS):
            continue
        results.append({
            "title": title[:160],
            "url": url[:2000],
            "snippet": str(row.get("snippet") or "").strip()[:260],
        })
    return results[:max_results]
