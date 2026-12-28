"""优质蛋白优先：数据化份量评分、小幅加分、可解释理由与安全边界。"""

import json
from pathlib import Path

from app.models import Recipe
from app.services.protein_quality import (
    high_quality_protein_fit,
    high_quality_protein_quality,
    high_quality_protein_sources,
)
from app.services.recipe_engine import recommend_recipes


def make_recipe(
    title: str,
    ingredients: list[tuple[str, str, str]],
    *,
    protein: float = 10,
    servings: int = 2,
    goal_tags: list[str] | None = None,
    allergens: list[str] | None = None,
) -> Recipe:
    return Recipe(
        title=title,
        ingredients=[
            {"name": name, "amount": amount, "unit": unit}
            for name, amount, unit in ingredients
        ],
        steps=["一", "二", "三"],
        servings=servings,
        time_minutes=10,
        calories_kcal=250,
        protein_g=protein,
        goal_tags=goal_tags or [],
        tasty_score=4.0,
        allergens=allergens or [],
    )


def test_fit_is_data_driven_and_amount_aware() -> None:
    chicken_tofu = make_recipe(
        "鸡胸豆腐",
        [("鸡胸肉", "200", "g"), ("豆腐", "200", "g")],
        protein=30,
    )
    egg = make_recipe("番茄炒蛋", [("番茄", "2", "个"), ("鸡蛋", "3", "个")], protein=18)
    broccoli = make_recipe("清炒西兰花", [("西兰花", "1", "颗"), ("蒜", "3", "瓣")], protein=8)
    lettuce = make_recipe("蒜蓉生菜", [("生菜", "1", "颗"), ("蒜", "3", "瓣")], protein=4)

    assert high_quality_protein_fit(chicken_tofu) == 1.0
    assert high_quality_protein_fit(egg) == 0.4725
    assert high_quality_protein_fit(broccoli) == 0.0
    assert high_quality_protein_fit(lettuce) == 0.0
    assert high_quality_protein_sources(egg) == ["鸡蛋"]
    assert high_quality_protein_sources(broccoli) == []

    # 同一道菜，鸡蛋从 2 个加到 4 个，优质蛋白评分随份量上升。
    two_eggs = make_recipe("蛋汤", [("鸡蛋", "2", "个")])
    four_eggs = make_recipe("蛋汤", [("鸡蛋", "4", "个")])
    assert high_quality_protein_fit(four_eggs) > high_quality_protein_fit(two_eggs)
    # 同样 3 个鸡蛋，份数越多每份越少。
    one_serving = make_recipe("番茄炒蛋", [("鸡蛋", "3", "个")], servings=1)
    two_servings = make_recipe("番茄炒蛋", [("鸡蛋", "3", "个")], servings=2)
    assert high_quality_protein_quality(one_serving).protein_g_per_serving > (
        high_quality_protein_quality(two_servings).protein_g_per_serving
    )
    assert high_quality_protein_fit(one_serving) == 0.945
    assert high_quality_protein_fit(two_servings) == 0.4725


def test_unknown_amount_falls_back_to_conservative_source_portion() -> None:
    unknown = make_recipe("鸡蛋羹", [("鸡蛋", "适量", "个")])

    quality = high_quality_protein_quality(unknown)

    assert quality.sources[0].label == "鸡蛋"
    assert quality.sources[0].quantified is False
    assert quality.sources[0].estimated_grams == 50.0
    assert quality.fit > 0


def test_small_bonus_prefers_high_quality_protein_on_close_scores() -> None:
    potato = make_recipe("A 土豆", [("土豆", "1", "个")], protein=5)
    chicken_tofu = make_recipe(
        "B 鸡胸豆腐",
        [("鸡胸肉", "150", "g"), ("豆腐", "150", "g"), ("西兰花", "1", "颗")],
        protein=30,
        goal_tags=["lose_fat"],
    )

    rows = recommend_recipes(
        [potato, chicken_tofu],
        ["土豆", "鸡胸肉", "豆腐"],
        goal="lose_fat",
        limit=1,
    )

    assert rows[0]["recipe"].title == "B 鸡胸豆腐"
    assert rows[0]["protein_fit"] == 1.0
    assert rows[0]["reason"].startswith("含优质蛋白主料（鸡胸肉、豆腐，约")
    assert "g/份）" in rows[0]["reason"]


def test_primary_score_still_beats_protein_bonus() -> None:
    potato = make_recipe("土豆", [("土豆", "1", "个")], protein=5)
    chicken = make_recipe("鸡胸肉", [("鸡胸肉", "150", "g")], protein=30)

    rows = recommend_recipes([chicken, potato], ["土豆"], limit=1)

    assert rows[0]["recipe"].title == "土豆"


def test_goal_and_safety_filters_still_take_priority() -> None:
    high_protein = make_recipe(
        "花生鸡胸",
        [("鸡胸肉", "150", "g"), ("花生", "30", "g")],
        protein=40,
        goal_tags=["lose_fat"],
        allergens=["花生"],
    )
    safe = make_recipe(
        "清炒西兰花",
        [("西兰花", "1", "颗"), ("蒜", "3", "瓣")],
        protein=8,
        goal_tags=["lose_fat"],
    )

    allergy_rows = recommend_recipes(
        [high_protein, safe],
        ["鸡胸肉", "花生", "西兰花", "蒜"],
        goal="lose_fat",
        exclude_allergens=["花生"],
    )
    avoid_rows = recommend_recipes(
        [high_protein, safe],
        ["鸡胸肉", "花生", "西兰花", "蒜"],
        goal="lose_fat",
        exclude_ingredient_terms=["鸡胸肉"],
    )

    assert [row["recipe"].title for row in allergy_rows] == ["清炒西兰花"]
    assert [row["recipe"].title for row in avoid_rows] == ["清炒西兰花"]


def test_preference_off_removes_bonus_badge_and_protein_reason() -> None:
    chicken = make_recipe("鸡胸肉", [("鸡胸肉", "150", "g"), ("土豆", "1", "个")], protein=30)
    potato = make_recipe("土豆", [("土豆", "1", "个")], protein=5)
    on = recommend_recipes([chicken, potato], ["鸡胸肉", "土豆"], limit=1)
    off = recommend_recipes(
        [chicken, potato], ["鸡胸肉", "土豆"], limit=1, prefer_high_quality_protein=False
    )
    assert on[0]["recipe"].title == "鸡胸肉"
    assert on[0]["protein_fit"] > 0 and on[0]["protein_badge"] == "优质蛋白优先"
    assert off[0]["recipe"].title == "土豆"
    assert off[0]["protein_fit"] == 0 and off[0]["protein_badge"] == ""
    assert "优质蛋白主料" not in off[0]["reason"]


def test_protein_quality_evidence_is_explicit() -> None:
    data = json.loads(
        (Path(__file__).resolve().parents[1] / "data" / "protein_quality.json").read_text(
            encoding="utf-8"
        )
    )
    levels = [source["evidence_level"] for source in data["sources"]]
    assert set(levels) <= {"usda_fdc", "usda_fdc_proxy", "cn_cdc", "local_estimate"}
    assert levels.count("usda_fdc") == data["evidence_summary"]["usda_fdc"] == 20
    assert levels.count("usda_fdc_proxy") == data["evidence_summary"]["usda_fdc_proxy"] == 8
    assert levels.count("cn_cdc") == data["evidence_summary"]["cn_cdc"] == 3
    assert levels.count("local_estimate") == data["evidence_summary"]["local_estimate"] == 0
    assert len(levels) == 31
    for source in data["sources"]:
        assert source["protein_per_100g"] > 0
        if source["evidence_level"] in {"usda_fdc", "usda_fdc_proxy"}:
            assert source["fdc_id"]
        if source["evidence_level"] == "usda_fdc_proxy":
            assert "代理" in source["evidence_note"]
        if source["evidence_level"] == "cn_cdc":
            assert source["evidence_id"] and source["evidence_url"].startswith(
                "https://nlc.chinanutri.cn/fq/foodinfo/"
            )


def test_cn_cdc_and_fndds_sources_distinguish_similar_names() -> None:
    def quality_for(ingredient: str, amount: str = "100", unit: str = "g"):
        recipe = make_recipe(
            f"测试{ingredient}",
            [(ingredient, amount, unit)],
            protein=1,
            servings=1,
        )
        return high_quality_protein_quality(recipe)

    qianzhang = quality_for("千张")
    doufupi = quality_for("豆腐皮")
    yuba = quality_for("腐竹")
    fish = quality_for("鱼肉")

    assert qianzhang.sources[0].key == "tofu_skin"
    assert qianzhang.protein_g_per_serving == 24.5
    assert doufupi.sources[0].key == "tofu_skin_dry"
    assert doufupi.protein_g_per_serving == 44.6
    assert yuba.sources[0].key == "yuba" and yuba.protein_g_per_serving == 44.6
    assert fish.sources[0].key == "fish" and fish.protein_g_per_serving == 17.2
