"""属性式回归（固定种子随机样例）：新的内联 penalty 与旧公式逐项等价、GL 估算边界不变量。

不依赖第三方属性测试库；用 200+ 组固定种子随机输入保证优化器重构没有改变打分数学。
"""

from __future__ import annotations

import math
import random

import pytest

from app.services.fitness_plan import _build_penalty_scorer
from app.services.medical_rules import DIABETES_MEAL_GL_PLAN_MAX, DIABETES_MEAL_GL_WARN, estimate_meal_gl


def _old_penalty(chosen, portions, targets, limits, tags):
    """a711f74 之前的打分公式（用 dict 查找、独立函数），仅作为属性测试参照。"""
    def rel_sq(actual, target):
        if target <= 0:
            return 0.0
        return ((actual - target) / target) ** 2

    def daily(actual, limit):
        if not limit:
            return 0.0
        base = max(float(limit), 1.0)
        return max(0.0, (actual - float(limit) * 0.98) / base) ** 2

    kcal = protein = carbs = fat = sodium = sugar = purine = 0.0
    value = 0.0
    for choice, portion in zip(chosen, portions, strict=True):
        m = choice["meta"]
        meal_carbs = float(m["carbs_g"]) * portion
        meal_fat = float(m["fat_g"]) * portion
        meal_sodium = float(m["sodium_mg"]) * portion
        meal_sugar = float(m["added_sugar_g"]) * portion
        kcal += float(m["calories_kcal"]) * portion
        protein += float(m["protein_g"]) * portion
        carbs += meal_carbs
        fat += meal_fat
        sodium += meal_sodium
        sugar += meal_sugar
        purine += float(m["purine_mg"]) * portion
        if "type2_diabetes" in tags:
            gi = m.get("gi_value")
            gl = m.get("gl_per_serving")
            meal_gl = float(gl) * portion if (gi is not None and gl is not None) else meal_carbs
            excess = meal_gl - (DIABETES_MEAL_GL_PLAN_MAX - 0.5)
            if excess > 0:
                value += 45.0 * (excess / DIABETES_MEAL_GL_PLAN_MAX) ** 2
            if meal_sugar > 9.5:
                value += 12.0 * ((meal_sugar - 9.5) / 10.0) ** 2
        if "hypertension" in tags and meal_sodium > 590.0:
            value += 40.0 * ((meal_sodium - 590.0) / 600.0) ** 2
        if "gout" in tags:
            meal_purine = float(m["purine_mg"]) * portion
            if meal_purine > 195.0:
                value += 30.0 * ((meal_purine - 195.0) / 200.0) ** 2
        if "hyperlipidemia" in tags and meal_fat > 24.5:
            value += 18.0 * ((meal_fat - 24.5) / 25.0) ** 2
    tk, tp, tc, tf = (float(targets[k]) for k in ("calories_kcal", "protein_g", "carbs_g", "fat_g"))
    value += 3.2 * rel_sq(kcal, tk) + 4.5 * rel_sq(protein, tp)
    value += 2.6 * rel_sq(carbs, tc) + 2.8 * rel_sq(fat, tf)
    for actual, target, tol, weight in ((kcal, tk, 0.08, 8.0), (protein, tp, 0.05, 10.0), (carbs, tc, 0.12, 7.0), (fat, tf, 0.12, 7.0)):
        if target > 0:
            excess = max(0.0, abs(actual - target) / target - tol)
            value += weight * excess * excess
    value += 50.0 * (
        daily(sodium, limits.get("sodium_mg")) + daily(sugar, limits.get("added_sugar_g"))
        + daily(purine, limits.get("purine_mg")) + daily(fat, limits.get("fat_g"))
    )
    return value


@pytest.mark.parametrize("seed", [1, 7, 42, 20261222])
def test_penalty_scorer_matches_reference_formula_for_random_inputs(seed: int) -> None:
    rng = random.Random(seed)
    tag_pool = ["type2_diabetes", "hypertension", "gout", "hyperlipidemia"]
    for _ in range(60):
        n = rng.randint(2, 5)
        chosen = []
        for _ in range(n):
            gi = rng.choice([None, 20, 45, 55, 70])
            carbs = round(rng.uniform(0, 80), 2)
            gl = estimate_meal_gl(carbs, gi) if gi is not None else None
            chosen.append({"meta": {
                "calories_kcal": round(rng.uniform(50, 500), 1), "protein_g": round(rng.uniform(0, 40), 2),
                "carbs_g": carbs, "fat_g": round(rng.uniform(0, 40), 2), "sodium_mg": round(rng.uniform(0, 1000), 1),
                "added_sugar_g": round(rng.uniform(0, 15), 2), "purine_mg": round(rng.uniform(0, 250), 1),
                "gi_value": gi, "gl_per_serving": gl,
            }})
        targets = {"calories_kcal": rng.uniform(1400, 3200), "protein_g": rng.uniform(60, 160),
                   "carbs_g": rng.uniform(150, 400), "fat_g": rng.uniform(40, 110)}
        limits = {key: (None if rng.random() < 0.35 else rng.uniform(65, 2400))
                  for key in ("sodium_mg", "added_sugar_g", "purine_mg", "fat_g")}
        tags = {tag for tag in tag_pool if rng.random() < 0.5}
        portions = [round(rng.uniform(0.5, 3.0), 2) for _ in range(n)]
        got = _build_penalty_scorer(chosen, targets, limits, tags)(portions)
        want = _old_penalty(chosen, portions, targets, limits, tags)
        assert math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-7), (seed, got, want,
                                                                      chosen, targets, limits, tags, portions)


def test_estimate_meal_gl_monotone_and_rounded_properties() -> None:
    rng = random.Random(20261222)
    for _ in range(300):
        carbs = round(rng.uniform(0, 120), 1)
        gi = rng.randint(0, 100)
        gl = estimate_meal_gl(carbs, gi)
        assert gl == round(carbs * gi / 100.0, 1)
        assert gl >= 0
        if carbs > 0:
            assert estimate_meal_gl(carbs, gi) >= estimate_meal_gl(carbs * 0.5, gi) - 1e-9
        if gi < 100:
            assert estimate_meal_gl(carbs, gi) <= estimate_meal_gl(carbs, 100)
    # 规则常量保持教育提醒/规划护栏分离
    assert DIABETES_MEAL_GL_WARN == 20.0 and DIABETES_MEAL_GL_PLAN_MAX == 40.0


def test_penalty_scorer_handles_zero_targets_without_division() -> None:
    chosen = [{"meta": {
        "calories_kcal": 200.0, "protein_g": 20.0, "carbs_g": 30.0, "fat_g": 8.0,
        "sodium_mg": 300.0, "added_sugar_g": 2.0, "purine_mg": 50.0,
        "gi_value": 50, "gl_per_serving": 15.0,
    }}]
    base = {"calories_kcal": 2000.0, "protein_g": 100.0, "carbs_g": 250.0, "fat_g": 70.0}
    limits = {"sodium_mg": None, "added_sugar_g": None, "purine_mg": None, "fat_g": None}
    for zero_key in ("calories_kcal", "protein_g", "carbs_g", "fat_g"):
        targets = dict(base)
        targets[zero_key] = 0.0
        got = _build_penalty_scorer(chosen, targets, limits, set())([1.5])
        want = _old_penalty(chosen, [1.5], targets, limits, set())
        assert math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-7), (zero_key, got, want)
