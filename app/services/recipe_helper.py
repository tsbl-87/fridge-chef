"""菜谱实用能力：按人数等比例换算用量，以及缺料时的替代建议（T-102）。"""

from __future__ import annotations

import re
from typing import Any

from app.models import Recipe

_APPROXIMATE_AMOUNTS = {"少许", "适量", "些许", "一点", "若干"}
_NUMBER_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(.*?)\s*$")
_HALF_PATTERN = re.compile(r"^半\s*(.*?)\s*$")

_SUBSTITUTIONS: dict[str, list[dict[str, str]]] = {
    "葱": [
        {"replace_with": "洋葱", "amount": "1 根葱可用约 1/4 个洋葱切碎", "note": "甜味更明显，少放一点更接近葱香。"},
        {"replace_with": "省略", "amount": "可省略", "note": "主要影响香气，不影响主料成熟。"},
    ],
    "姜": [
        {"replace_with": "姜粉", "amount": "1 小块姜约用 1/4 小勺姜粉", "note": "出锅前放入，味道更集中。"},
        {"replace_with": "省略", "amount": "可省略", "note": "去腥会弱一些，肉类要先处理干净。"},
    ],
    "蒜": [
        {"replace_with": "蒜粉", "amount": "1 瓣蒜约用 1/4 小勺蒜粉", "note": "后放，避免受热过久发苦。"},
        {"replace_with": "省略", "amount": "可省略", "note": "蒜香会减少，不影响火候。"},
    ],
    "干辣椒": [
        {"replace_with": "小米辣", "amount": "2 个干辣椒约用 1 个新鲜小米辣", "note": "鲜辣更冲，先放半个试辣度。"},
        {"replace_with": "辣椒粉", "amount": "约 1/4 小勺", "note": "后放并快速翻匀，防止糊锅。"},
    ],
    "番茄": [
        {"replace_with": "罐装去皮番茄", "amount": "等量，连汁使用", "note": "酸味往往更明显，可少放一点糖。"},
        {"replace_with": "番茄酱加水", "amount": "1 个番茄约用 1 汤匙番茄酱加 2 汤匙水", "note": "含糖量可能更高，口味偏甜。"},
    ],
    "鸡蛋": [
        {"replace_with": "嫩豆腐", "amount": "1 个鸡蛋约用 80 g 嫩豆腐", "note": "只适合炒、煮等做法；口感更软。对豆制品过敏时不要替换。"},
    ],
    "青椒": [
        {"replace_with": "彩椒", "amount": "等量", "note": "辣度更低、甜味更明显。"},
    ],
    "鸡胸肉": [
        {"replace_with": "去皮鸡腿肉", "amount": "等量", "note": "多炒 2 到 3 分钟，确认中心熟透。"},
    ],
    "牛肉": [
        {"replace_with": "去皮鸡腿肉", "amount": "等量", "note": "快炒更快熟，减少加热时间。"},
        {"replace_with": "香菇", "amount": "等量", "note": "素食替代，鲜味更足，口感不同。"},
    ],
    "牛腩": [
        {"replace_with": "牛腱肉", "amount": "等量", "note": "更适合炖煮；炖煮时间相近。"},
        {"replace_with": "鸡腿肉", "amount": "等量", "note": "更易熟，炖煮时间缩短到约 20 分钟。"},
    ],
    "牛肉末": [
        {"replace_with": "猪肉末", "amount": "等量", "note": "风味更接近家常炒菜。"},
    ],
    "猪肉末": [
        {"replace_with": "鸡胸肉末", "amount": "等量", "note": "更瘦，炒制时要多加一点水保持嫩度。"},
    ],
    "猪里脊": [
        {"replace_with": "鸡胸肉", "amount": "等量", "note": "更瘦，避免久煮。"},
    ],
    "五花肉": [
        {"replace_with": "猪梅花肉", "amount": "等量", "note": "脂肪略少，口感没有五花肉软。"},
    ],
    "牛里脊": [
        {"replace_with": "鸡胸肉", "amount": "等量", "note": "更瘦，炒制时间稍短。"},
    ],
    "豆腐": [
        {"replace_with": "嫩豆腐", "amount": "等量", "note": "更软、更容易碎，翻动要轻。"},
        {"replace_with": "豆干", "amount": "等量", "note": "口感更韧，先切薄片更入味。"},
    ],
    "土豆": [
        {"replace_with": "山药", "amount": "等量", "note": "更黏软，炒制时间可缩短一点。"},
    ],
    "西兰花": [
        {"replace_with": "菜花", "amount": "等量", "note": "烹煮时间相近，不要过久。"},
    ],
    "木耳": [
        {"replace_with": "香菇", "amount": "等量", "note": "口感更软，香气更浓。"},
    ],
    "香菇": [
        {"replace_with": "口蘑", "amount": "等量", "note": "水分更多，炖煮会缩短一点。"},
    ],
    "牛奶": [
        {"replace_with": "无糖豆浆", "amount": "等量", "note": "先确认大豆不过敏，风味会不同。"},
        {"replace_with": "燕麦奶", "amount": "等量", "note": "热量和蛋白质可能更低。"},
    ],
    "燕麦": [
        {"replace_with": "即食燕麦片", "amount": "等量", "note": "更容易泡软。"},
        {"replace_with": "小米", "amount": "等量", "note": "需要多煮几分钟。"},
    ],
    "酸奶": [
        {"replace_with": "无糖酸奶", "amount": "等量", "note": "若原谱是含糖酸奶，甜度会降低。"},
        {"replace_with": "原味酸奶", "amount": "等量", "note": "口感更淡，可按口味加一点水果。"},
    ],
    "黑胡椒": [
        {"replace_with": "白胡椒粉", "amount": "约为原用量的 1/2", "note": "辛香更直接，先少量放。"},
    ],
    "生抽": [
        {"replace_with": "酱油", "amount": "等量", "note": "颜色可能更深，先尝咸淡。"},
        {"replace_with": "省略", "amount": "可省略", "note": "用少量盐补基础咸味即可。"},
    ],
    "醋": [
        {"replace_with": "柠檬汁", "amount": "1 汤匙醋约用 1.5 汤匙柠檬汁", "note": "酸味更清新。"},
    ],
    "淀粉": [
        {"replace_with": "玉米淀粉", "amount": "等量", "note": "勾芡效果相近。"},
    ],
    "花椒粉": [
        {"replace_with": "五香粉", "amount": "约 1/3 用量", "note": "麻味会弱一些。"},
    ],
    "孜然": [
        {"replace_with": "孜然粉", "amount": "等量", "note": "香气更细，出锅前放。"},
    ],
}


def _format_number(value: float) -> str:
    rounded = round(float(value), 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _parse_amount(raw: Any) -> tuple[float | None, str]:
    text = str(raw or "").strip()
    if not text or text in _APPROXIMATE_AMOUNTS:
        return None, ""
    match = _NUMBER_PATTERN.match(text)
    if match:
        return float(match.group(1)), match.group(2).strip()
    match = _HALF_PATTERN.match(text)
    if match:
        return 0.5, match.group(1).strip()
    return None, ""


def _amount_text(quantity: float, unit: str) -> str:
    number = _format_number(quantity)
    return f"{number} {unit}".strip()


def _nutrient(recipe: Recipe, servings: float) -> dict[str, Any]:
    return {
        "calories_kcal": round((recipe.calories_kcal or 0) * servings),
        "protein_g": round((recipe.protein_g or 0) * servings, 1),
        "carbs_g": None if recipe.carbs_g is None else round(recipe.carbs_g * servings, 1),
        "fat_g": None if recipe.fat_g is None else round(recipe.fat_g * servings, 1),
    }


def scale_recipe(recipe: Recipe, target_servings: float) -> dict[str, Any]:
    """把一份菜谱的用料按目标人数等比例换算，营养按每份估算值给出。"""
    target = float(target_servings)
    if target <= 0:
        raise ValueError("份数必须大于 0")
    base = float(recipe.servings or 1)
    factor = target / base
    ingredients: list[dict[str, Any]] = []
    for item in recipe.ingredients or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        raw_amount = item.get("amount")
        unit = str(item.get("unit") or "").strip()
        quantity, suffix = _parse_amount(raw_amount)
        if quantity is not None:
            effective_unit = unit or suffix
            ingredients.append({
                "name": name,
                "base_amount": _amount_text(quantity, effective_unit),
                "scaled_amount": _amount_text(quantity * factor, effective_unit),
                "scalable": True,
                "note": "",
            })
        else:
            ingredients.append({
                "name": name,
                "base_amount": str(raw_amount or "").strip() or "按口味",
                "scaled_amount": str(raw_amount or "").strip() or "按口味",
                "scalable": False,
                "note": "没有具体数值，按口味少量加入，不随人数硬换算。",
            })
    return {
        "recipe_id": recipe.id,
        "title": recipe.title,
        "base_servings": base,
        "target_servings": target,
        "factor": round(factor, 3),
        "ingredients": ingredients,
        "per_serving": _nutrient(recipe, 1),
        "total_for_target": _nutrient(recipe, target),
        "note": "营养数字为估算，仅供参考，不构成医疗建议。用量按原谱人数等比例换算。",
    }


def _clean_names(names: list[str]) -> list[str]:
    cleaned: list[str] = []
    for name in names or []:
        text = str(name).strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _normalize(name: str) -> str:
    return re.sub(r"[\s，,、/]+", "", str(name)).lower()


def _is_available(ingredient: str, available: list[str]) -> bool:
    target = _normalize(ingredient)
    for item in available:
        have = _normalize(item)
        if have and (have in target or target in have):
            return True
    return False


def _fallback_options(name: str) -> list[dict[str, str]]:
    if any(marker in name for marker in ("盐", "糖", "油", "酱", "醋", "粉", "椒")):
        return [
            {"replace_with": "先省略或减量", "amount": "少量试味", "note": "调味料缺一样通常可以省略或改变用量，不要一次性加多。"},
        ]
    return [
        {"replace_with": "告诉我你手边有什么", "amount": "先不要按相同用量替换", "note": "这个食材暂时没有固定的可靠替代，可以先问一句，再按现有食材判断。"},
    ]


def substitution_advice(recipe: Recipe, available: list[str]) -> dict[str, Any]:
    """按现有食材判断缺料，并给出可执行的替代选项（不按过敏原自动放行）。"""
    have = _clean_names(available)
    missing: list[dict[str, Any]] = []
    for item in recipe.ingredients or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name or _is_available(name, have):
            continue
        options = _SUBSTITUTIONS.get(name) or _fallback_options(name)
        missing.append({"name": name, "options": options})
    return {
        "recipe_id": recipe.id,
        "title": recipe.title,
        "have": have,
        "missing": missing,
        "all_available": len(missing) == 0,
        "note": "替代只针对口味与做法。过敏原、医嘱、孕期或慢病限制优先；不确定是否过敏时，不要尝试替代食材。",
    }
