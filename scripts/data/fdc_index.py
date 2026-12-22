"""从 USDA FDC 静态 JSON 构建紧凑营养成分索引（搜索/核对用，不改仓库）。"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_parser = argparse.ArgumentParser(description="从 USDA FDC 静态下载 zip 构建查询索引（不写仓库数据）")
_parser.add_argument("--cache", default=str(ROOT / ".fdc_cache"), help="存放 3 个官方 zip 的目录")
_parser.add_argument("--out", default=str(ROOT / ".fdc_cache" / "fdc_index.json"))
_args = _parser.parse_args()
CACHE = Path(_args.cache)
OUT = Path(_args.out)
OUT.parent.mkdir(parents=True, exist_ok=True)
ZIPS = [
    "FoodData_Central_foundation_food_json_2026-10-29.zip",
    "FoodData_Central_sr_legacy_food_json_2018-04.zip",
    "FoodData_Central_survey_food_json_2024-10-31.zip",
]
IDS = {1008: "kcal", 2047: "kcal_atwater_general", 2048: "kcal_atwater_specific", 1003: "protein",
       1005: "carbs", 1004: "fat", 1079: "fiber", 1093: "sodium", 2000: "sugars", 1235: "added_sugar"}
out = []
for z in ZIPS:
    with zipfile.ZipFile(CACHE / z) as f:
        name = [i.filename for i in f.infolist() if i.filename.endswith(".json")][0]
        data = json.loads(f.read(name))
        arr = next(v for v in data.values() if isinstance(v, list))
        for food in arr:
            vals = {}
            for fn in food.get("foodNutrients") or []:
                n = fn.get("nutrient") or {}
                nid = n.get("id")
                if nid in IDS and IDS[nid] not in vals:
                    amt = fn.get("amount", fn.get("value"))
                    if isinstance(amt, (int, float)):
                        vals[IDS[nid]] = float(amt)
            out.append({
                "id": food.get("fdcId"), "desc": food.get("description"), "type": food.get("dataType"),
                "cat": food.get("foodCategory") if isinstance(food.get("foodCategory"), str) else (food.get("foodCategory") or {}).get("description") if isinstance(food.get("foodCategory"), dict) else "",
                **{k: vals.get(k) for k in ("kcal", "kcal_atwater_specific", "kcal_atwater_general", "protein", "carbs", "fat", "fiber", "sodium", "sugars", "added_sugar")},
            })
OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
print("indexed", len(out), "types", {t: sum(1 for x in out if x["type"] == t) for t in {x["type"] for x in out}})
