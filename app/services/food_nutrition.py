"""本地食物营养库：每 100g 估算值，用于营养查询工具、慢病规则与餐食估算。

生产环境不携带默认食物营养库数据；测试通过环境变量指向测试夹具。
历史内置样本不是权威检测结果。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.models import FoodNutrition

DEFAULT_DATA_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "food_nutrition.json"
DEFAULT_SOURCES_FILE = DEFAULT_DATA_FILE.with_name("food_sources.json")
_FOOD_SOURCES_CACHE: dict[str, dict[str, Any]] | None = None


def _catalog_file() -> Path:
    override = os.environ.get("FRIDGECHEF_FOOD_CATALOG_FILE", "").strip()
    return Path(override) if override else DEFAULT_DATA_FILE


def _sources_file() -> Path:
    override = os.environ.get("FRIDGECHEF_FOOD_SOURCES_FILE", "").strip()
    if override:
        return Path(override)
    return _catalog_file().with_name("food_sources.json")


def _food_sources() -> dict[str, dict[str, Any]]:
    global _FOOD_SOURCES_CACHE
    if _FOOD_SOURCES_CACHE is None:
        try:
            raw = json.loads(_sources_file().read_text(encoding="utf-8"))
            items = raw.get("foods") or {}
            _FOOD_SOURCES_CACHE = items if isinstance(items, dict) else {}
        except (OSError, json.JSONDecodeError):
            _FOOD_SOURCES_CACHE = {}
    return _FOOD_SOURCES_CACHE


def evidence_level_for(food_name: str, source: str = "") -> str:
    """宏量/纤维/钠的证据等级：fdc_matched（直接对应）/ fdc_proxy（代理条目）/ local_estimate。

    这是“宏量成分”的证据等级；GI/嘌呤/添加糖仍全部本地估算（见 evidence._note）。
    运行时若来源清单缺失，则退回按 source 文本判断，不冒充 USDA。
    """
    record = _food_sources().get(food_name)
    if record is not None:
        if record.get("status") != "usda_matched":
            return "local_estimate"
        note = str(record.get("mapping_note") or "")
        # 明确标注“直接匹配”的条目为直接对应；其余（代理/取某通用条目/部位不同）归为 proxy。
        if note.startswith("英文规范名直接匹配") or note.startswith("FDC Foundation："):
            return "fdc_matched"
        return "fdc_proxy"
    if "USDA FoodData Central" in source and "保留本地估算" not in source:
        return "fdc_proxy"
    return "local_estimate"
PURINE_LABELS = {"low": "低", "medium": "中", "high": "高"}
GROUP_LABELS = {
    "vegetable": "蔬菜",
    "fruit": "水果",
    "dairy": "奶类",
    "whole_grain": "全谷物 / 薯类",
    "staple": "主食",
    "protein": "优质蛋白",
    "fat": "坚果 / 油脂",
    "drink": "饮品",
    "other": "其他",
}
BALANCE_GROUPS = ("vegetable", "fruit", "dairy", "whole_grain", "protein")


def _normalize(text: str) -> str:
    return re.sub(r"[\s，,、/（）()]+", "", str(text or "")).lower()


def load_food_catalog(path: Path | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path is not None else _catalog_file()
    if not target.is_file():
        return []
    with target.open(encoding="utf-8") as fh:
        rows = json.load(fh)
    return rows if isinstance(rows, list) else []


def seed_food_nutrition(session: Session, rows: list[dict[str, Any]] | None = None) -> int:
    """幂等导入食物营养库（按 food_name 唯一）。返回新增数量。"""
    items = rows if rows is not None else load_food_catalog()
    existing = {
        row.food_name: row
        for row in session.exec(select(FoodNutrition)).all()
    }
    created = 0
    changed = False
    for item in items:
        name = str(item.get("food_name") or "").strip()
        if not name:
            continue
        if name in existing:
            # 旧库补全逐条来源/版本声明（不覆盖已有人工审校的不同来源）。
            provided = str(item.get("source") or "").strip()
            current_source = str(existing[name].source or "")
            if provided and (not current_source or "非权威" in current_source or "课程演示" in current_source):
                if current_source != provided:
                    existing[name].source = provided
                    session.add(existing[name])
                    changed = True
            continue
        payload = {key: value for key, value in item.items() if key in FoodNutrition.model_fields and key != "id"}
        row = FoodNutrition(**payload)
        session.add(row)
        existing[name] = row
        created += 1
    if created or changed:
        session.commit()
    session.info.pop("food_nutrition_catalog", None)
    return created


def ensure_food_nutrition(session: Session) -> None:
    """表为空时自动种子（供工具 / API 在不重启的情况下也能用）。"""
    if session.exec(select(FoodNutrition)).first() is None:
        seed_food_nutrition(session)


def catalog_rows(session: Session) -> list[FoodNutrition]:
    """请求内缓存整张食物表：慢病餐单/估算高频调用不再反复全表加载。"""
    cached = session.info.get("food_nutrition_catalog")
    if cached is None:
        ensure_food_nutrition(session)
        cached = list(session.exec(select(FoodNutrition)).all())
        if cached:
            session.info["food_nutrition_catalog"] = cached
    return cached


def food_to_dict(row: FoodNutrition, *, grams: float | None = None) -> dict[str, Any]:
    base = {
        "food_name": row.food_name,
        "food_group": row.food_group,
        "food_group_label": GROUP_LABELS.get(row.food_group, row.food_group),
        "serving_grams": row.serving_grams,
        "per_100g": {
            "calories_kcal": row.calories_kcal,
            "protein_g": row.protein_g,
            "carbs_g": row.carbs_g,
            "fat_g": row.fat_g,
            "fiber_g": row.fiber_g,
            "sodium_mg": row.sodium_mg,
            "added_sugar_g": row.added_sugar_g,
            "gi_value": row.gi_value,
            "purine_mg": row.purine_mg,
            "purine_level": row.purine_level,
            "purine_level_label": PURINE_LABELS.get(row.purine_level, row.purine_level),
        },
        "source": row.source or "本地食物营养估计表（data/food_nutrition.json），仅供参考",
        "evidence_level": evidence_level_for(row.food_name, row.source or ""),
        "evidence": {
            "macros_fiber_sodium": evidence_level_for(row.food_name, row.source or ""),
            "gi": "local_estimate",
            "purine": "local_estimate",
            "added_sugar": "local_estimate",
            "estimate_fields": ["gi", "purine", "added_sugar"],
            "uncertainty_note": (
                "GI、嘌呤、添加糖没有逐项权威来源，也未给出经校准的数值区间；"
                "只能当作本地估算的定性/近似参考，不能当精确值或医学结论。"
            ),
            "note": (
                "evidence_level 只描述宏量/纤维/钠的宏量成分来源；GI、嘌呤、添加糖为本地估算，"
                "USDA FDC 不提供；不是临床或营养师审校结论。"
            ),
        },
    }
    if grams is not None:
        factor = float(grams) / 100.0
        base["grams"] = float(grams)
        base["nutrition"] = {
            "calories_kcal": round(row.calories_kcal * factor, 1),
            "protein_g": round(row.protein_g * factor, 1),
            "carbs_g": round(row.carbs_g * factor, 1),
            "fat_g": round(row.fat_g * factor, 1),
            "fiber_g": round(row.fiber_g * factor, 1),
            "sodium_mg": round(row.sodium_mg * factor, 1),
            "added_sugar_g": round(row.added_sugar_g * factor, 1),
            "purine_mg": round(row.purine_mg * factor, 1),
        }
    return base


def match_foods(session: Session, query: str) -> list[FoodNutrition]:
    """按食材 / 菜品名查找可能的食物条目，最长匹配优先。"""
    text = _normalize(query)
    if not text:
        return []
    rows = catalog_rows(session)
    contained: list[tuple[int, FoodNutrition, str]] = []
    for row in rows:
        names = [row.food_name, *(row.aliases or [])]
        for name in names:
            key = _normalize(name)
            if not key:
                continue
            if text == key:
                return [row]
            if key in text:
                contained.append((len(key), row, key))
    contained.sort(key=lambda pair: (-pair[0], pair[1].food_name))
    seen: set[int] = set()
    kept_keys: list[str] = []
    result: list[FoodNutrition] = []
    for _, row, key in contained:
        # 长词已覆盖短词（如“无糖酸奶”覆盖“酸奶”），避免同一食材被重复估算。
        if any(key in longer and len(longer) > len(key) for longer in kept_keys):
            continue
        ident = int(row.id or id(row))
        if ident not in seen:
            seen.add(ident)
            result.append(row)
            kept_keys.append(key)
    return result


def find_food(session: Session, query: str) -> FoodNutrition | None:
    matches = match_foods(session, query)
    return matches[0] if matches else None


def search_foods(session: Session, query: str, limit: int = 5) -> list[FoodNutrition]:
    """先精确 / 包含匹配；没有命中时按 food_name / alias 的字面包含反向搜索。"""
    ensure_food_nutrition(session)
    exact = match_foods(session, query)
    limit = max(1, min(int(limit), 10))
    if exact:
        return exact[:limit]
    text = _normalize(query)
    rows = catalog_rows(session)
    scored: list[tuple[int, FoodNutrition]] = []
    for row in rows:
        hay = _normalize(" ".join([row.food_name, *(row.aliases or [])]))
        score = sum(1 for ch in set(text) if ch in hay)
        if text and (text in hay or hay in text):
            score += 10
        if score:
            scored.append((score, row))
    scored.sort(key=lambda pair: (-pair[0], pair[1].food_name))
    return [row for _, row in scored[:limit]]


def lookup_nutrition(session: Session, query: str, grams: float = 100.0) -> dict[str, Any]:
    """营养查询工具 / API 共用：找不到返回 found=False 而不会编造。"""
    grams = max(1.0, float(grams))
    matches = match_foods(session, query)
    if not matches:
        return {
            "found": False,
            "query": query,
            "message": "本地营养库没有找到这个食物；可以换一个更常见的名称，或使用联网搜索，不要把估算当精确值。",
        }
    row = matches[0]
    result = {"found": True, "query": query, **food_to_dict(row, grams=grams)}
    if len(matches) > 1:
        result["other_matches"] = [item.food_name for item in matches[1:5]]
    return result


def foods_in_text(session: Session, name: str) -> list[FoodNutrition]:
    """返回菜名里出现的营养库条目（用于估算隐藏的食材风险）。"""
    return match_foods(session, name)


# ---------------------------------------------------------------------------
# 餐食估算：没有用户手填 / OCR 精确值时，用菜名 + 宏量做保守估算。
# 结果一律注明“估算”，不能当检测报告或医疗结论。
# ---------------------------------------------------------------------------
_HIGH_GI_WORDS = ("米饭", "炒饭", "白粥", "稀饭", "馒头", "白面包", "糯米", "土豆泥", "蛋糕", "糖醋", "可乐", "蜂蜜", "果汁", "含糖", "奶茶")
_HIGH_SUGAR_WORDS = ("糖醋", "蜜汁", "拔丝", "可乐", "蛋糕", "奶茶", "蜂蜜", "甜点", "糖水", "冰淇淋", "冰激凌")
_HIGH_PURINE_WORDS = ("动物内脏", "猪肝", "鸡肝", "海鲜", "虾", "蟹", "贝", "沙丁鱼", "凤尾鱼", "火锅", "浓汤", "肉汤", "排骨汤", "鱼籽")
_HIGH_SODIUM_WORDS = ("腊肉", "咸菜", "咸", "腌", "泡菜", "榨菜", "火腿", "香肠", "腊肠", "方便面", "培根", "卤", "火锅")
_LOW_SODIUM_WORDS = ("清蒸", "水煮", "凉拌", "沙拉", "水果", "蒸")
_VEG_WORDS = ("菜", "瓜", "茄", "笋", "菇", "萝卜", "番茄", "西红柿", "西兰花", "菠菜", "生菜", "海带", "木耳", "白菜", "胡萝卜")
_FRUIT_WORDS = ("苹果", "香蕉", "橙", "莓", "水果", "梨", "桃", "葡萄", "猕猴桃")
_DAIRY_WORDS = ("牛奶", "酸奶", "奶", "芝士", "奶酪")
_WHOLE_GRAIN_WORDS = ("燕麦", "全麦", "糙米", "玉米", "红薯", "地瓜")
_PROTEIN_WORDS = ("蛋", "鸡", "牛", "猪", "羊", "肉", "鱼", "虾", "豆腐", "豆浆", "豆干", "排骨")


def estimate_dish_profile(
    session: Session,
    dish_name: str,
    *,
    calories_kcal: float = 0,
    protein_g: float = 0,
    carbs_g: float | None = None,
    fat_g: float | None = None,
    fiber_g: float | None = None,
    added_sugar_g: float | None = None,
    sodium_mg: float | None = None,
    gi_value: int | None = None,
    purine_level: str | None = None,
    purine_mg: float | None = None,
    food_groups: list[str] | None = None,
) -> dict[str, Any]:
    """补齐缺失字段；用户 / OCR 明确给出的值优先，不由估算覆盖。"""
    name = str(dish_name or "")
    matched = foods_in_text(session, name)
    kcal = max(0.0, float(calories_kcal or 0))
    protein = max(0.0, float(protein_g or 0))
    # 未知宏量按“扣掉蛋白质后的热量”做个保守拆分，保证统计里不缺项。
    remaining_energy = max(0.0, kcal - protein * 4.0)
    if carbs_g is None and fat_g is None:
        carbs = remaining_energy * 0.55 / 4.0
        fat = remaining_energy * 0.45 / 9.0
    elif carbs_g is None:
        fat = max(0.0, float(fat_g or 0))
        carbs = max(0.0, remaining_energy - fat * 9.0) / 4.0
    elif fat_g is None:
        carbs = max(0.0, float(carbs_g or 0))
        fat = max(0.0, remaining_energy - carbs * 4.0) / 9.0
    else:
        carbs = max(0.0, float(carbs_g))
        fat = max(0.0, float(fat_g))

    def _has_any(words: tuple[str, ...]) -> bool:
        return any(word in name for word in words)

    # 食物大类
    groups: list[str] = []
    for group in food_groups or []:
        if group in GROUP_LABELS and group not in groups:
            groups.append(group)
    for row in matched:
        if row.food_group in GROUP_LABELS and row.food_group not in groups:
            groups.append(row.food_group)
    for words, group in (
        (_VEG_WORDS, "vegetable"),
        (_FRUIT_WORDS, "fruit"),
        (_DAIRY_WORDS, "dairy"),
        (_WHOLE_GRAIN_WORDS, "whole_grain"),
        (_PROTEIN_WORDS, "protein"),
    ):
        if _has_any(words) and group not in groups:
            groups.append(group)
    # 只保留均衡度用的五个主类，但保留其它组供查询；均衡评分会自己筛。
    if not groups and kcal > 0:
        groups = ["other"]

    # 膳食纤维
    if fiber_g is not None:
        fiber = max(0.0, float(fiber_g))
    else:
        matched_fiber = 0.0
        for row in matched:
            matched_fiber += float(row.fiber_g or 0) * max(0.3, float(row.serving_grams or 100) / 100)
            if matched_fiber >= 12:
                break
        if matched_fiber <= 0:
            matched_fiber = (
                2.5 if "vegetable" in groups else 0.0
            ) + (2.0 if "fruit" in groups else 0.0) + (3.0 if "whole_grain" in groups else 0.0)
        fiber = round(min(20.0, matched_fiber), 1)

    # 添加糖
    if added_sugar_g is not None:
        sugar = max(0.0, float(added_sugar_g))
    else:
        sugar = 0.0
        for row in matched:
            sugar += float(row.added_sugar_g or 0) * max(0.3, float(row.serving_grams or 100) / 100)
        if _has_any(_HIGH_SUGAR_WORDS):
            sugar += min(25.0, max(12.0, kcal * 0.05))
        elif "drink" in groups and "甜" in name:
            sugar += 12.0
        sugar = round(min(80.0, sugar), 1)

    # 混合餐 GI 只作粗估：按匹配食材的碳水贡献加权，而不是取最高食材 GI 冒充整餐 GI。
    if gi_value is not None:
        gi: int | None = int(gi_value)
    else:
        weighted = [
            (int(row.gi_value), max(0.0, float(row.carbs_g or 0)) * max(1.0, float(row.serving_grams or 100)) / 100.0)
            for row in matched
            if row.gi_value is not None and row.gi_value > 0
        ]
        total_weight = sum(weight for _, weight in weighted)
        gi = round(sum(value * weight for value, weight in weighted) / total_weight) if total_weight > 0 else None
        if _has_any(_HIGH_GI_WORDS):
            gi = max(gi or 0, 78)
    if gi is not None and gi > 110:
        gi = 110

    # 嘌呤：优先用实际 mg（用户/OCR 给定，或按匹配食材每100g × 估计份量）；等级只作派生标签。
    assumed_mg = {"low": 30.0, "medium": 110.0, "high": 250.0}
    matched_mg = sum(
        float(row.purine_mg or 0.0) * max(0.3, float(row.serving_grams or 100) / 100.0)
        for row in matched[:6]
    )
    explicit_level = None
    if purine_level:
        explicit_level = {"低": "low", "中": "medium", "高": "high"}.get(
            str(purine_level).strip().lower(), str(purine_level).strip().lower()
        )
        if explicit_level not in {"low", "medium", "high"}:
            explicit_level = "medium"
    if purine_mg is not None:
        purine_value = max(0.0, float(purine_mg))
    else:
        purine_value = matched_mg
    if explicit_level is not None:
        level = explicit_level
        if purine_mg is None:
            purine_value = max(purine_value, assumed_mg[level])
    else:
        matched_levels = [row.purine_level for row in matched if row.purine_level in {"low", "medium", "high"}]
        if "high" in matched_levels or _has_any(_HIGH_PURINE_WORDS):
            level = "high"
        elif "medium" in matched_levels or protein >= 20:
            level = "medium"
        else:
            level = "low"
        if purine_value <= 0:
            purine_value = assumed_mg[level]
        if purine_value >= 200 or level == "high":
            level = "high"
        elif purine_value >= 100 and level == "low":
            level = "medium"
    purine_value = round(min(3000.0, purine_value), 1)

    # 钠：本地营养库粗略估算 + 烹饪盐 / 高盐关键词。
    if sodium_mg is not None:
        sodium = max(0.0, float(sodium_mg))
    else:
        matched_sodium = sum(
            float(row.sodium_mg or 0) * max(0.3, float(row.serving_grams or 100) / 100) * 0.5
            for row in matched[:4]
        )
        base = max(140.0, kcal * 0.9)
        if _has_any(_LOW_SODIUM_WORDS):
            base *= 0.7
        if _has_any(_HIGH_SODIUM_WORDS):
            base = max(base * 1.6, 900.0)
        sodium = round(min(4000.0, base + min(matched_sodium, 900.0)), 1)

    return {
        "fiber_g": round(fiber, 1),
        "carbs_g": round(carbs, 1),
        "fat_g": round(fat, 1),
        "added_sugar_g": round(sugar, 1),
        "gi_value": gi,
        "purine_level": level,
        "purine_mg": purine_value,
        "sodium_mg": round(sodium, 1),
        "food_groups": groups,
        "estimated": True,
        "note": "没有精确营养标签时由菜名和宏量估算，仅供参考。",
    }
