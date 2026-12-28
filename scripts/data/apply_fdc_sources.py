"""把 USDA FDC 权威成分应用到测试夹具食物库，并生成逐条来源清单。"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_parser = argparse.ArgumentParser(description="把审定的 USDA FDC 宏量应用回 food_nutrition 并生成 food_sources 溯源")
_parser.add_argument("--index", default=str(ROOT / ".fdc_cache" / "fdc_index.json"))
_parser.add_argument("--repo", default=str(ROOT))
_args = _parser.parse_args()
REPO = Path(_args.repo)
idx = json.loads(Path(_args.index).read_text(encoding="utf-8"))
existing_sources = {}
_sources_path = REPO / "test_support" / "fixtures" / "food_sources.json"
if _sources_path.exists():
    try:
        existing_sources = json.loads(_sources_path.read_text(encoding="utf-8")).get("foods", {})
    except json.JSONDecodeError:
        existing_sources = {}
by_id = {int(x["id"]): x for x in idx}
foods_path = REPO / "test_support" / "fixtures" / "food_nutrition.json"
foods = json.loads(foods_path.read_text(encoding="utf-8"))

# 本地食物 -> 选定的 USDA FDC id（None = 没有可靠对应条目，保留本地估算并标 local_estimate）
MAPPING: dict[str, int | None] = {
    "鸡胸肉": 2646170, "鸡蛋": 171287, "牛奶": 171265, "米饭": 168878, "糙米饭": 169704,
    "燕麦": 173904, "全麦面包": 172688, "白面包": 174924, "面条": 168926, "馒头": None,
    "土豆": 170026, "红薯": 168482, "玉米": 169999, "西兰花": 170379, "菠菜": 168462,
    "生菜": 169249, "黄瓜": 168409, "番茄": 170457, "苹果": 171688, "香蕉": 173944,
    "橙子": 169097, "蓝莓": 171711, "酸奶": None, "无糖酸奶": 171284, "豆腐": 172476,
    "豆浆": 173768, "牛肉": 171776, "牛腩": 168666, "猪里脊": 168312, "五花肉": 167812,
    "鸡腿肉": 172385, "三文鱼": 173686, "虾": 175179, "鲈鱼": 174184, "排骨": 167853,
    "猪肝": 167862, "海带": 168457, "香菇": 169242, "木耳": None, "胡萝卜": 170393,
    "白菜": 169979, "花生": 172430, "核桃": 170187, "白粥": 2708418, "奶茶": 2710506,
    "可乐": 174852, "蛋糕": 172704, "腊肉": None, "咸菜": None, "火腿肠": None,
    "浓肉汤": None, "啤酒": 168746, "豆干": None, "蜂蜜": 169640, "果汁": 169098,
    "燕麦奶": 2257046, "土豆泥": 170493, "海鲜": None, "鸡翅": 172390, "羊肉": 172481,
    "白砂糖": 169655, "菜花": 169986, "彩椒": 170108, "芹菜": 169988, "西葫芦": 169291,
    "芦笋": 168389, "冬瓜": 170069, "绿豆芽": 169957, "茄子": 169228, "鹰嘴豆": 173757,
    "大麦仁": 170285,
}
NOTES = {
    "鸡胸肉": "FDC Foundation：去皮去骨生鸡胸肉；原条目为 USDA 新库。",
    "面条": "USDA 无中式挂面/碱面条目，取通用熟鸡蛋面（无盐）作代理。",
    "土豆": "取生土豆（带皮可食部）；GI 66 是文献中煮土豆的常见值，状态与条目不同。",
    "玉米": "取煮熟甜玉米（不加盐）。",
    "豆浆": "取 light unsweetened soy milk（加钙）作代理。",
    "牛肉": "取 composite 精瘦肉（0 英寸修脂，select，生）作代理。",
    "牛腩": "取牛胸腩 brisket flat half（带脂，1/8 英寸修脂，生）。",
    "猪里脊": "取猪 tenderloin（lean and fat，生）；本地旧值脂肪略高。",
    "五花肉": "取猪腹部生肉（SR Legacy）。",
    "鸡腿肉": "取带皮去骨? 实际条目为 broiler thigh, meat and skin, raw。",
    "三文鱼": "取大西洋野生三文鱼生肉。",
    "虾": "取混合种生虾。",
    "鲈鱼": "取淡水鲈鱼混合种生肉。",
    "排骨": "取猪 spareribs（lean and fat，生）。",
    "海带": "取生海带 kelp raw（旧本地值偏低）。",
    "白粥": "取 FDC Survey 的 Congee（白粥）。",
    "奶茶": "取 FDC Survey 的 Tea, hot, with milk（热奶茶，未加糖口味的代表条目）。",
    "可乐": "取常规含咖啡因/不加糖? 实际条目为 Beverages, carbonated, cola, regular。",
    "蛋糕": "取商业 prepared pound cake（butter）作代理；非具体某款蛋糕。",
    "燕麦奶": "取 Foundation Oat milk, unsweetened, plain, refrigerated。",
    "土豆泥": "取 home-prepared, whole milk added。",
    "羊肉": "取 Lamb foreshank（lean and fat, choice, raw）作代理；非具体部位。",
    "酸奶": "USDA 无对应中式原味加糖酸奶条目，保留本地估算。",
    "馒头": "FDC 无馒头/steamed bread 条目，保留本地估算。",
    "木耳": "FDC 仅有干木耳（Fungi, Cloud ears, dried，284 kcal/100g），与本地水发状态不一致，保留本地估算。",
    "腊肉": "FDC 仅有西式 cured bacon/salt pork，与中式腊肉工艺不同，保留本地估算。",
    "咸菜": "FDC 无中式腌菜条目，保留本地估算。",
    "火腿肠": "FDC 无对应中式火腿肠条目，保留本地估算。",
    "浓肉汤": "FDC beef broth 条目能量远低于本地浓汤估算，保留本地估算。",
    "豆干": "FDC 无中式压榨豆干条目（firm tofu 接近豆腐），保留本地估算。",
    "海鲜": "泛称食材，FDC 无单一对应条目，保留本地估算。",
}


def state_of(desc: str) -> str:
    d = desc.lower()
    if "cooked" in d or "boiled" in d or "roasted" in d or "braised" in d or "fried" in d:
        return "熟制（FDC 条目为 cooked/boiled/roasted 等）"
    if "dry" in d or "dried" in d:
        return "干制（FDC 条目为 dry/dried）"
    if "raw" in d or "unprepared" in d or "fresh" in d:
        return "生/未烹调（FDC 条目为 raw/unprepared）"
    return "未注明（以 FDC 条目描述为准）"


out_foods = []
sources = {}
matched = 0
for f in foods:
    name = f["food_name"]
    if name not in MAPPING:
        raise SystemExit(f"missing mapping: {name}")
    fdc_id = MAPPING[name]
    # 幂等：重跑时必须沿用首次导入前的本地原值，不能把 USDA 导入后的值当成 local_before。
    prior = existing_sources.get(name, {})
    if isinstance(prior.get("local_before"), dict) and prior["local_before"].get("calories_kcal") is not None:
        before = prior["local_before"]
    else:
        before = {k: f.get(k) for k in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sodium_mg", "sugars_total_g", "gi_value", "added_sugar_g", "purine_mg", "purine_level")}
    rec = {
        "food_name": name,
        "status": "local_estimate",
        "gi_value": f.get("gi_value"),
        "gi_source": "本地估算/课程演示值；USDA FoodData Central 不提供 GI，尚未逐条对照权威 GI 表，待注册营养师复核",
        "mapping_note": NOTES.get(name, "英文规范名直接匹配（按描述词与宏量核对）。"),
        "local_before": before,
        "source": f.get("source", ""),
    }
    if fdc_id is None:
        f["source"] = "课程演示用本地估算 V1.1（2026-12-21：无可靠 USDA FDC 对应条目，保留本地估算；待注册营养师复核）"
        rec["source"] = f["source"]
    else:
        x = by_id[fdc_id]
        matched += 1
        kcal = x.get("kcal") if x.get("kcal") is not None else (x.get("kcal_atwater_specific") if x.get("kcal_atwater_specific") is not None else x.get("kcal_atwater_general"))
        rec.update({
            "status": "usda_matched",
            "fdc_id": fdc_id,
            "fdc_description": x["desc"],
            "data_type": x["type"],
            "state": state_of(x["desc"]),
            "basis": "每 100 g 可食部（USDA FDC nutrient amounts 即以 100 g edible portion 计）",
            "fdc_per_100g": {k: x.get(k) for k in ("kcal", "kcal_atwater_specific", "kcal_atwater_general", "protein", "carbs", "fat", "fiber", "sodium", "sugars", "added_sugar")},
            "fdc_url": f"https://fdc.nal.usda.gov/food-details/{fdc_id}/foods",
        })
        # 权威宏量与膳食纤维/钠替换；FDC 缺值时保留本地估算
        if kcal is not None:
            f["calories_kcal"] = round(float(kcal), 1)
        if x.get("protein") is not None:
            f["protein_g"] = round(float(x["protein"]), 2)
        if x.get("carbs") is not None and x["carbs"] >= 0:
            f["carbs_g"] = round(float(x["carbs"]), 2)
        if x.get("fat") is not None and x["fat"] >= 0:
            f["fat_g"] = round(float(x["fat"]), 2)
        if x.get("fiber") is not None:
            f["fiber_g"] = round(float(x["fiber"]), 2)
        if x.get("sodium") is not None:
            f["sodium_mg"] = round(float(x["sodium"]), 1)
        rec["source"] = f"USDA FoodData Central FDC {fdc_id}：{x['desc']}（{x['type']}，每 100 g 可食部；2026-12-21 导入）"
        rec["local_after"] = {k: f.get(k) for k in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sodium_mg")}
        rec["unchanged_fields"] = "added_sugar_g / purine_mg / purine_level / gi_value 仍为本地估算（USDA FDC 不提供这些字段；GI 需权威 GI 表与营养师复核）"
        f["source"] = rec["source"]
    sources[name] = rec
    out_foods.append(f)

foods_path.write_text(json.dumps(out_foods, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
prov = {
    "generated_at": date.today().isoformat(),
    "dataset": "USDA FoodData Central 静态下载：Foundation Foods 2026-10-29；SR Legacy 2018-04；Survey (FNDDS) 2024-10-31",
    "downloaded_from": "https://fdc.nal.usda.gov/download-datasets/",
    "summary": {"total": len(out_foods), "usda_matched": matched, "local_estimate": len(out_foods) - matched},
    "notes": [
        "匹配条目按每 100 g 可食部（USDA 口径）导入 calories/protein/carbs/fat/fiber/sodium；原值与导入值都保留在 local_before / local_after 便于审计。",
        "added_sugar_g、purine_mg/purine_level、gi_value 不是 USDA FDC 提供的字段，仍为本地估算，不得当作权威值。",
        "部分条目为代理匹配（如面条→egg noodles、奶茶→hot tea with milk、羊肉→foreshank、蛋糕→pound cake），mapping_note 已注明。",
        "GI 证据：USDA FDC 不提供 GI；本地 gi_value 尚未逐条对照权威 GI 表，gi_source 均如实标注，需注册营养师复核。",
        "USDA FoodData Central 数据本身也有混合菜/品牌差异；本清单不是营养师审校或医疗结论。",
    ],
    "foods": sources,
}
(REPO / "test_support" / "fixtures" / "food_sources.json").write_text(json.dumps(prov, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("matched", matched, "local", len(out_foods) - matched)
