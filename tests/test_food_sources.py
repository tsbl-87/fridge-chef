"""权威食物成分来源清单：71 条食物逐条有来源/匹配状态/GI 边界声明。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "test_support" / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_food_sources_cover_all_foods_with_truthful_status() -> None:
    foods = _load("food_nutrition.json")
    prov = _load("food_sources.json")
    names = {f["food_name"] for f in foods}
    assert len(foods) == 71 and names == set(prov["foods"])
    assert prov["summary"] == {"total": 71, "usda_matched": 62, "local_estimate": 9}
    allowed_types = {"Foundation", "SR Legacy", "Survey (FNDDS)"}
    for food in foods:
        rec = prov["foods"][food["food_name"]]
        assert rec["source"] == food["source"] and rec["source"].strip()
        assert rec["gi_source"].startswith("本地估算")
        assert rec["local_before"]["gi_value"] == food["gi_value"]  # GI 未冒充 USDA 数据
        if rec["status"] == "usda_matched":
            assert rec["data_type"] in allowed_types
            assert isinstance(rec["fdc_id"], int) and rec["fdc_description"]
            assert rec["basis"].startswith("每 100 g 可食部")
            assert rec["state"]
            assert rec["fdc_url"] == f"https://fdc.nal.usda.gov/food-details/{rec['fdc_id']}/foods"
            assert "USDA FoodData Central" in food["source"] and str(rec["fdc_id"]) in food["source"]
            fdc = rec["fdc_per_100g"]
            if fdc["kcal"] is not None:
                assert abs(float(food["calories_kcal"]) - float(fdc["kcal"])) <= 0.2
            if fdc["protein"] is not None:
                assert abs(float(food["protein_g"]) - float(fdc["protein"])) <= 0.02
            assert rec["local_after"]["calories_kcal"] == food["calories_kcal"]
            assert rec["mapping_note"]
            assert "added_sugar_g / purine_mg / purine_level / gi_value" in rec["unchanged_fields"] or "still" in rec["unchanged_fields"].lower() or "unchanged" in rec["unchanged_fields"].lower() or "仍为本地估算" in rec["unchanged_fields"]
        else:
            assert rec["status"] == "local_estimate"
            assert "USDA FDC" in food["source"] and "保留本地估算" in food["source"]
            assert rec["local_before"]["calories_kcal"] == food["calories_kcal"]
            assert "fdc_id" not in rec


def test_matched_foods_use_nonnegative_fdc_macros_and_keep_estimate_fields() -> None:
    foods = _load("food_nutrition.json")
    prov = _load("food_sources.json")
    matched = [f for f in foods if prov["foods"][f["food_name"]]["status"] == "usda_matched"]
    assert len(matched) == 62
    for food in matched:
        for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sodium_mg"):
            assert food[key] is not None and float(food[key]) >= 0
        # 这些不是 USDA FDC 字段，仍由本地估算/规则提供，来源清单里明确写了。
        assert food["gi_value"] is not None
        assert food["purine_level"] in {"low", "medium", "high"}
        assert food["added_sugar_g"] is not None
    # 代表性核对：白粥/米饭/鸡胸肉采用 FDC 新值，而不是旧估算。
    by_name = {f["food_name"]: f for f in foods}
    assert by_name["白粥"]["calories_kcal"] == 39.0
    assert by_name["米饭"]["calories_kcal"] == 130.0
    assert by_name["鸡胸肉"]["protein_g"] == 22.5
    assert by_name["鹰嘴豆"]["protein_g"] == 8.86
    assert by_name["大麦仁"]["calories_kcal"] == 123.0
    assert any("GI" in note for note in _load("food_sources.json")["notes"])


def test_lookup_nutrition_exposes_evidence_levels_without_overclaiming() -> None:
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, create_engine

    from app.database import init_db
    from app.services.food_nutrition import lookup_nutrition, seed_food_nutrition

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(engine)
    with Session(engine) as session:
        seed_food_nutrition(session)
        direct = lookup_nutrition(session, "鸡蛋")
        proxy = lookup_nutrition(session, "面条")
        local = lookup_nutrition(session, "酸奶")
        assert direct["evidence_level"] == "fdc_matched"
        assert proxy["evidence_level"] == "fdc_proxy"
        assert local["evidence_level"] == "local_estimate"
        for item in (direct, proxy, local):
            ev = item["evidence"]
            assert ev["macros_fiber_sodium"] == item["evidence_level"]
            # 这三个字段 USDA FDC 不提供，必须始终承认仍是本地估算。
            assert ev["gi"] == ev["purine"] == ev["added_sugar"] == "local_estimate"
            assert "本地估算" in ev["note"] or "不是临床" in ev["note"]
            assert ev["estimate_fields"] == ["gi", "purine", "added_sugar"]
            assert "未给出经校准" in ev["uncertainty_note"]
    engine.dispose()
