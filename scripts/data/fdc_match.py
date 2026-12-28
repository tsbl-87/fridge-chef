"""对 71 条本地食物给出 USDA FDC 候选匹配（按描述词 + 宏量接近度），供人工审定。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_parser = argparse.ArgumentParser(description="按描述词+宏量给本地食物列 USDA FDC 候选，供人工审定")
_parser.add_argument("--index", default=str(ROOT / ".fdc_cache" / "fdc_index.json"))
_parser.add_argument("--foods", default=str(ROOT / "test_support" / "fixtures" / "food_nutrition.json"))
_parser.add_argument("--out", default=str(ROOT / ".fdc_cache" / "fdc_candidates.json"))
_args = _parser.parse_args()
idx = json.loads(Path(_args.index).read_text(encoding="utf-8"))
local = json.loads(Path(_args.foods).read_text(encoding="utf-8"))
Path(_args.out).parent.mkdir(parents=True, exist_ok=True)
by_name = {x["food_name"]: x for x in local}

# 本地名 -> 需求词（全部出现）、排除词、偏好类型顺序
RULES = {
 "鸡胸肉": (["chicken", "breast", "raw"], ["skin", "fried", "flour", "deli", "gravy"], "SR Legacy"),
 "鸡蛋": (["egg", "whole", "raw", "fresh"], [], "SR Legacy"),
 "牛奶": (["milk", "whole", "3.25"], [], "SR Legacy"),
 "米饭": (["rice", "white", "long-grain", "cooked"], ["fried", "flour"], "SR Legacy"),
 "糙米饭": (["rice", "brown", "long-grain", "cooked"], [], "SR Legacy"),
 "燕麦": (["oats", "regular", "quick", "dry"], [], "SR Legacy"),
 "全麦面包": (["bread", "whole-wheat", "commercially prepared"], [], "SR Legacy"),
 "白面包": (["bread", "white", "commercially prepared"], [], "SR Legacy"),
 "面条": (["noodles", "egg", "cooked"], [], "SR Legacy"),
 "馒头": (["steamed", "bread"], [], "Survey (FNDDS)"),
 "土豆": (["potatoes", "flesh", "skin", "raw"], [], "SR Legacy"),
 "红薯": (["sweet", "potato", "raw"], [], "SR Legacy"),
 "玉米": (["corn", "sweet", "yellow"], ["canned", "cream"], "SR Legacy"),
 "西兰花": (["broccoli", "raw"], [], "SR Legacy"),
 "菠菜": (["spinach", "raw"], [], "SR Legacy"),
 "生菜": (["lettuce", "green leaf", "raw"], [], "SR Legacy"),
 "黄瓜": (["cucumber", "peel", "raw"], [], "SR Legacy"),
 "番茄": (["tomatoes", "red", "ripe", "raw"], [], "SR Legacy"),
 "苹果": (["apples", "raw", "skin"], ["juice", "sauce"], "SR Legacy"),
 "香蕉": (["bananas", "raw"], [], "SR Legacy"),
 "橙子": (["oranges", "raw", "commercial"], ["juice"], "SR Legacy"),
 "蓝莓": (["blueberries", "raw"], [], "SR Legacy"),
 "酸奶": (["yogurt", "plain"], ["nonfat", "greek"], "SR Legacy"),
 "无糖酸奶": (["yogurt", "plain", "whole milk"], [], "SR Legacy"),
 "豆腐": (["tofu", "raw", "regular"], [], "SR Legacy"),
 "豆浆": (["soymilk", "original"], ["chocolate"], "SR Legacy"),
 "牛肉": (["beef", "composite", "lean", "raw"], [], "SR Legacy"),
 "牛腩": (["beef", "brisket", "raw"], [], "SR Legacy"),
 "猪里脊": (["pork", "tenderloin", "lean", "raw"], [], "SR Legacy"),
 "五花肉": (["pork", "belly", "raw"], [], "SR Legacy"),
 "鸡腿肉": (["chicken", "thigh", "raw"], [], "SR Legacy"),
 "三文鱼": (["salmon", "raw"], ["smoked", "canned"], "SR Legacy"),
 "虾": (["crustaceans", "shrimp", "raw"], [], "SR Legacy"),
 "鲈鱼": (["bass", "raw"], [], "SR Legacy"),
 "排骨": (["pork", "spareribs", "raw"], [], "SR Legacy"),
 "猪肝": (["pork", "liver", "raw"], [], "SR Legacy"),
 "海带": (["seaweed", "kelp", "raw"], [], "SR Legacy"),
 "香菇": (["mushrooms", "shiitake", "raw"], [], "SR Legacy"),
 "木耳": (["mushrooms", "wood ear"], [], "SR Legacy"),
 "胡萝卜": (["carrots", "raw"], ["juice", "canned"], "SR Legacy"),
 "白菜": (["cabbage", "chinese", "raw"], ["pak-choi"], "SR Legacy"),
 "花生": (["peanuts", "raw"], ["dry-roasted", "oil-roasted"], "SR Legacy"),
 "核桃": (["walnuts"], ["glazed"], "SR Legacy"),
 "白粥": (["rice", "porridge"], [], "Survey (FNDDS)"),
 "奶茶": (["milk tea"], [], "Survey (FNDDS)"),
 "可乐": (["carbonated", "cola"], [], "SR Legacy"),
 "蛋糕": (["cake", "commercially prepared"], ["pie", "frosting"], "SR Legacy"),
 "腊肉": (["pork", "cured", "raw"], [], "SR Legacy"),
 "咸菜": (["pickles", "cucumber"], [], "SR Legacy"),
 "火腿肠": (["sausage", "frankfurter"], [], "SR Legacy"),
 "浓肉汤": (["soup", "beef", "broth"], [], "SR Legacy"),
 "啤酒": (["alcoholic beverage", "beer", "regular"], ["light"], "SR Legacy"),
 "豆干": (["tofu", "dried"], [], "SR Legacy"),
 "蜂蜜": (["honey"], ["honey roasted"], "SR Legacy"),
 "果汁": (["orange", "juice", "raw"], [], "SR Legacy"),
 "燕麦奶": (["oat", "milk"], [], "Foundation"),
 "土豆泥": (["potatoes", "mashed"], ["dehydrated"], "SR Legacy"),
 "海鲜": (["seafood"], ["imitation"], "Survey (FNDDS)"),
 "鸡翅": (["chicken", "wing", "raw"], [], "SR Legacy"),
 "羊肉": (["lamb", "raw"], ["separable lean only"], "SR Legacy"),
 "白砂糖": (["sugars", "granulated"], [], "SR Legacy"),
 "菜花": (["cauliflower", "raw"], [], "SR Legacy"),
 "彩椒": (["peppers", "sweet", "red", "raw"], [], "SR Legacy"),
 "芹菜": (["celery", "raw"], [], "SR Legacy"),
 "西葫芦": (["squash", "summer", "zucchini", "raw"], [], "SR Legacy"),
 "芦笋": (["asparagus", "raw"], [], "SR Legacy"),
 "冬瓜": (["waxgourd", "raw"], [], "SR Legacy"),
 "绿豆芽": (["mung beans", "sprouted", "raw"], [], "SR Legacy"),
 "茄子": (["eggplant", "raw"], [], "SR Legacy"),
 "鹰嘴豆": (["chickpeas", "cooked", "boiled"], ["flour"], "SR Legacy"),
 "大麦仁": (["barley", "pearled", "cooked"], ["flour"], "SR Legacy"),
}
KW = ["鸡肉","鸡胸肉","鸡腿肉","鸡翅","炸鸡","烤鸡"]
out = {}
for f in local:
    name = f["food_name"]
    r = RULES.get(name)
    cands = []
    if r:
        must, excl, pref = r
        for x in idx:
            d = (x["desc"] or "").lower()
            if all(t.lower() in d for t in must) and not any(t.lower() in d for t in excl):
                cands.append(x)
    lk, lp, lc, lf = f.get("calories_kcal", 0) or 1, f.get("protein_g", 0), f.get("carbs_g", 0), f.get("fat_g", 0)
    def dist(x, lk=lk, lp=lp, lc=lc, lf=lf):
        k = x.get("kcal") or x.get("kcal_atwater_specific") or x.get("kcal_atwater_general") or 0
        return abs(k - lk) / max(lk, 1) + abs((x.get("protein") or 0) - lp) / max(lp, 5) + abs((x.get("carbs") or 0) - lc) / max(lc, 5) + abs((x.get("fat") or 0) - lf) / max(lf, 5)
    cands.sort(key=lambda x: (0 if x["type"] == ("SR Legacy" if pref == "SR Legacy" else pref) else 1, dist(x)))
    out[name] = cands[:4]
    print(f"\n### {name} 本地: {lk:.0f} kcal P{lp} C{lc} F{lf} | rules={'Y' if r else 'N'} matches={len(cands)}")
    for x in cands[:3]:
        k = x.get("kcal") or x.get("kcal_atwater_specific") or x.get("kcal_atwater_general")
        print(f"   {x['id']} [{x['type']}] {x['desc'][:95]} | {k} P{x.get('protein')} C{x.get('carbs')} F{x.get('fat')} fib{x.get('fiber')} Na{x.get('sodium')} sug{x.get('sugars')}")
Path(_args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
