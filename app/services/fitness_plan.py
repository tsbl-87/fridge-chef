"""健身餐单与采购清单（T-104）。

推荐顺序固定为：收藏且营养达标 → 同口味画像达标 → 其他达标健身菜。
数字来自现有 TDEE / 宏量目标和菜谱估算，不编造营养数值。
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import random
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from sqlmodel import Session, col, select

from app.config import settings
from app.models import Favorite, PantryItem, Recipe, User
from app.services.favorite_profile import build_favorite_profile
from app.services.fitness import (
    ACTIVITY_LABELS,
    GOAL_LABELS,
    profile_direction,
    targets_for_day_type,
    targets_for_user,
)
from app.services.food_nutrition import estimate_dish_profile
from app.services.medical_rules import (
    DIABETES_MEAL_GL_PLAN_MAX,
    day_limits,
    estimate_meal_gl,
    evaluate_day_totals,
    evaluate_meal,
    recipe_risk_flags,
)
from app.services.nutrition_context import build_nutrition_context
from app.services.recipe_engine import recommend_recipes
from app.services.recipe_helper import scale_recipe

MEAL_SLOTS: dict[str, dict[str, Any]] = {
    "breakfast": {"label": "早餐", "share": 0.25},
    "lunch": {"label": "午餐", "share": 0.35},
    "dinner": {"label": "晚餐", "share": 0.30},
    "snack": {"label": "加餐", "share": 0.10},
    "pre_workout": {"label": "练前餐", "share": 0.20},
    "post_workout": {"label": "练后餐", "share": 0.25},
    "regular": {"label": "日常正餐", "share": 0.30},
}
DAY_SLOTS = ("breakfast", "lunch", "dinner", "snack")
TRAINING_DAY_SLOTS: tuple[tuple[str, float], ...] = (
    ("breakfast", 0.24),
    ("lunch", 0.30),
    ("snack", 0.08),
    ("post_workout", 0.14),
    ("dinner", 0.24),
)
SLOT_LABELS = {
    "breakfast": "早餐",
    "lunch": "午餐",
    "dinner": "晚餐",
    "snack": "加餐",
    "pre_workout": "练前餐",
    "post_workout": "练后餐",
    "regular": "日常正餐",
}

# 餐单搜索的确定性预算：结果仍只按原达标口径判定，预算只限制穷举深度。
# 菜谱很少、宏量目标无法达到时，原来会扫满 48 个 variant 并对每种日型做 500 次重启；
# 这些搜索不能把不可行组合变成达标，却会把一次回复拖到数秒以上。
_DAILY_RESTART_TRIALS = 250
_DAILY_RESTART_PASSES: int | None = 1
_DAILY_RESTART_STARTS = ("ones",)
_DAILY_RESTART_REFINE = False
_WEEKLY_SCAN_MAX_VARIANTS = 48
_WEEKLY_SCAN_MAX_MISSES = 8
_WEEKLY_SCAN_BUDGET_SECONDS = 0.95
_ALT_SEARCH_CANDIDATES = 8
_ALT_SEARCH_PASSES = 2


class FitnessPlanError(ValueError):
    """健身餐单缺少必要档案或参数时给出可读原因。"""


def _slot_fit(recipe: Recipe, slot: str) -> float:
    title = recipe.title or ""
    scenes = set(recipe.meal_scenes or [])
    tags = set(recipe.tags or [])
    kcal = float(recipe.calories_kcal or 0)
    protein = float(recipe.protein_g or 0)
    carbs = float(recipe.carbs_g or 0)
    fat = float(recipe.fat_g or 0)
    if slot == "breakfast":
        if "早餐" in scenes or "早餐" in tags:
            return 1.0
        if kcal <= 350 and (recipe.time_minutes or 99) <= 20:
            return 0.45
        return 0.05
    if slot == "snack":
        if any(word in title for word in ("酸奶", "牛奶", "燕麦", "红薯", "水果", "香蕉")):
            return 1.0
        if "早餐" in scenes or "甜品" in tags:
            return 0.7
        if kcal <= 250:
            return 0.45
        return 0.05
    if slot == "pre_workout":
        if carbs >= 20 and fat <= 15:
            return 1.0
        if carbs >= 15 and kcal <= 450:
            return 0.6
        return 0.2
    if slot == "post_workout":
        if protein >= 20 and carbs >= 15:
            return 1.0
        if protein >= 15:
            return 0.7
        return 0.25
    if slot in {"lunch", "dinner"} and ("早餐" in scenes or "早餐" in tags):
        # 早餐专属菜在正餐里降权，避免糖尿病等受限餐单只剩早餐杯 / 饼。
        return 0.15
    return 1.0


def _nutrition_ok(recipe: Recipe, goal: str, goal_fit: float) -> bool:
    if goal == "maintain":
        return True
    if goal in {"lose_fat", "lose_weight"}:
        return goal_fit >= 0.6 and (recipe.calories_kcal or 0) <= 450 and (recipe.protein_g or 0) >= 10
    if goal == "gain_muscle":
        return goal_fit >= 0.6 and (recipe.protein_g or 0) >= 15
    if goal == "gain_weight":
        return goal_fit >= 0.6 or ((recipe.calories_kcal or 0) >= 350 and (recipe.protein_g or 0) >= 12)
    if goal == "body_recomp":
        return (goal_fit >= 0.8 or (recipe.protein_g or 0) >= 15) and (recipe.calories_kcal or 0) <= 550
    return goal_fit >= 0.6


def _tier(row: dict[str, Any], goal: str) -> int:
    recipe = row["recipe"]
    if not _nutrition_ok(recipe, goal, float(row.get("goal_fit") or 0)):
        return 9
    if row.get("is_favorite"):
        return 0
    if (row.get("profile_fit") or 0) >= 0.25:
        return 1
    return 2


def _tier_label(tier: int, goal_label: str) -> str:
    if tier == 0:
        return f"你收藏过的菜，符合当前{goal_label}营养要求"
    if tier == 1:
        return f"和你收藏的口味、主食材接近，符合{goal_label}营养要求"
    if tier == 2:
        return f"符合当前{goal_label}目标的通用健身菜"
    return "按这一餐的场景做的份量搭配，用于补足全天目标"


def _portion_for(recipe: Recipe, target_kcal: float) -> float:
    kcal = float(recipe.calories_kcal or 0)
    if kcal <= 0:
        return 1.0
    raw = target_kcal / kcal
    rounded = round(raw * 2) / 2
    return max(0.5, min(2.5, rounded))


def _macro_score(
    recipe: Recipe,
    target_kcal: float,
    target_protein: float,
    target_carbs: float,
    target_fat: float,
) -> float:
    portions = _portion_for(recipe, target_kcal)
    actual_kcal = float(recipe.calories_kcal or 0) * portions
    if actual_kcal <= 0:
        return 0.0
    gaps = [
        0.25 * abs(actual_kcal - target_kcal) / max(target_kcal, 1),
        0.30 * abs((recipe.protein_g or 0) * portions - target_protein) / max(target_protein, 1),
        0.25 * abs((recipe.carbs_g or 0) * portions - target_carbs) / max(target_carbs, 1),
        0.20 * abs((recipe.fat_g or 0) * portions - target_fat) / max(target_fat, 1),
    ]
    return max(0.0, 1.0 - sum(gaps))


def _set_meal_portions(entry: dict[str, Any], portions: float) -> None:
    """改一份餐的份数并按每份营养重算（估算）。"""
    entry["recipe_servings"] = round(float(portions), 2)
    for total_key, per_key, digits in (
        ("calories_kcal", "calories_per_serving_kcal", 0),
        ("protein_g", "protein_per_serving_g", 1),
        ("carbs_g", "carbs_per_serving_g", 1),
        ("fat_g", "fat_per_serving_g", 1),
    ):
        per = entry.get(per_key)
        if per is None:
            entry[total_key] = None if total_key != "calories_kcal" else 0
            continue
        value = float(per) * float(portions)
        entry[total_key] = int(round(value)) if digits == 0 else round(value, digits)


def _recipe_blocked_for_user(
    session: Session, user: User, recipe: Recipe, *,
    profile: dict[str, Any] | None = None, flags: list[dict[str, Any]] | None = None,
) -> bool:
    """慢病餐单候选过滤：单餐上限风险 + 糖尿病优先只保留估算为中低 GI 的菜。"""
    if not user.chronic_tags:
        return False
    if flags is None:
        flags = recipe_risk_flags(session, user, recipe, profile=profile)
    if any(
        flag.get("code") in {"high_gi", "high_sugar", "high_sodium", "high_purine", "high_fat"}
        for flag in flags
    ):
        return True
    if "type2_diabetes" in user.chronic_tags:
        if profile is None:
            profile = estimate_dish_profile(
                session, recipe.title or "",
                calories_kcal=float(recipe.calories_kcal or 0), protein_g=float(recipe.protein_g or 0),
                carbs_g=recipe.carbs_g, fat_g=recipe.fat_g,
            )
        gi = profile.get("gi_value")
        if gi is None:
            # 碳水不低的菜无法确认 GI 时，不放入糖尿病专属餐单。
            if float(recipe.carbs_g or 0) > 20:
                return True
        elif int(gi) > 55:
            return True
    return False


def _rebalance_protein(selected: list[dict[str, Any]], target_protein: float) -> None:
    """单日餐单：把总蛋白质收进目标的 ±5%，通过小幅调整已有菜品的份数，不凭空加菜。"""
    if not selected or target_protein <= 0:
        return
    for _ in range(len(selected) + 1):
        total = sum(float(item.get("protein_g") or 0) for item in selected)
        gap = target_protein - total
        if abs(gap) <= target_protein * 0.05:
            return
        adjusted = False
        for item in sorted(selected, key=lambda row: float(row.get("protein_g") or 0), reverse=True):
            per = float(item.get("protein_per_serving_g") or 0)
            if per <= 0:
                continue
            current = float(item.get("recipe_servings") or 1)
            new_portions = max(0.5, min(2.5, current + gap / per))
            new_portions = round(new_portions, 2)
            if abs(new_portions - current) < 0.02:
                continue
            _set_meal_portions(item, new_portions)
            adjusted = True
            break
        if not adjusted:
            return


def _recipe_metrics(recipe: Recipe, profile: dict[str, Any]) -> dict[str, Any]:
    """单份菜的可优化营养档案；宏量取菜谱值，微量取统一的菜名估算。"""
    gi = profile.get("gi_value")
    carbs = float(profile.get("carbs_g") or 0.0)
    return {
        "calories_kcal": float(recipe.calories_kcal or 0.0),
        "protein_g": float(recipe.protein_g or 0.0),
        "carbs_g": carbs,
        "fat_g": float(profile.get("fat_g") or 0.0),
        "fiber_g": float(profile.get("fiber_g") or 0.0),
        "added_sugar_g": float(profile.get("added_sugar_g") or 0.0),
        "sodium_mg": float(profile.get("sodium_mg") or 0.0),
        "purine_mg": float(profile.get("purine_mg") or 0.0),
        "purine_level": str(profile.get("purine_level") or "low"),
        "gi_value": gi,
        "gl_per_serving": estimate_meal_gl(carbs, gi),
        "food_groups": list(profile.get("food_groups") or []),
    }


def _diabetes_gl_within_guardrail(meta: dict[str, Any], portion: float) -> bool:
    """糖尿病餐单的份量护栏：已知 GI 时每餐估算 GL ≤ 40；未知 GI 时按 GI=100 的最坏情形要求本餐碳水 ≤ 40 g。

    注意：这是规划护栏，不是医疗阈值；evaluate_meal 的 high_gl 教育提醒阈值是 GL ≥ 20。
    """
    # 与 _build_plan_entry / evaluate_meal 使用同一份（四舍五入到 0.1 g 的）本餐碳水。
    carbs = round(float(meta.get("carbs_g") or 0.0) * float(portion), 1)
    gi = meta.get("gi_value")
    if gi is None:
        return carbs <= DIABETES_MEAL_GL_PLAN_MAX
    gl = estimate_meal_gl(carbs, gi)
    return gl is not None and gl <= DIABETES_MEAL_GL_PLAN_MAX


def _max_portion_for_diabetes_gl(meta: dict[str, Any], ceiling: float = 3.0) -> float | None:
    """满足糖尿病单餐 GL 规划护栏的最大份数（向下取到 0.01）；0.5 份也不满足时返回 None。"""
    gi = meta.get("gi_value")
    carbs = float(meta.get("carbs_g") or 0.0)
    gl_per_serving = meta.get("gl_per_serving")
    if gi is not None:
        if gl_per_serving is None:
            return None
        base = float(gl_per_serving)
    else:
        base = carbs
    if base <= 0:
        return ceiling
    portion = min(ceiling, int((DIABETES_MEAL_GL_PLAN_MAX / base) * 100) / 100.0)
    while portion >= 0.5 and not _diabetes_gl_within_guardrail(meta, portion):
        portion = round(portion - 0.01, 2)
    return portion if portion >= 0.5 else None


def _rel_sq(actual: float, target: float) -> float:
    if target <= 0:
        return 0.0
    return ((actual - target) / target) ** 2


def _build_penalty_scorer(
    chosen: list[dict[str, Any]],
    targets: dict[str, float],
    limits: dict[str, float | None],
    tags: set[str],
) -> Callable[[list[float]], float]:
    """预编译每道菜的系数，返回份数向量 -> 惩罚值 的打分函数。

    性能关键路径：每次餐单生成最多会调用该闭包数十万次。这里把目标、上限与
    容差提前换算成局部常量并内联公式，去掉热循环里的函数调用与重复除法；
    数学式与旧版逐项一致。
    """
    entries = [
        (
            float(choice["meta"].get("calories_kcal") or 0.0),
            float(choice["meta"].get("protein_g") or 0.0),
            float(choice["meta"].get("carbs_g") or 0.0),
            float(choice["meta"].get("fat_g") or 0.0),
            float(choice["meta"].get("sodium_mg") or 0.0),
            float(choice["meta"].get("added_sugar_g") or 0.0),
            float(choice["meta"].get("purine_mg") or 0.0),
            choice["meta"].get("gi_value"), choice["meta"].get("gl_per_serving"),
        )
        for choice in chosen
    ]
    has_diabetes = "type2_diabetes" in tags
    has_hypertension = "hypertension" in tags
    has_gout = "gout" in tags
    has_hyperlipidemia = "hyperlipidemia" in tags

    tk = float(targets["calories_kcal"])
    tp = float(targets["protein_g"])
    tc = float(targets["carbs_g"])
    tf = float(targets["fat_g"])
    inv_tk = 1.0 / tk if tk > 0 else 0.0
    inv_tp = 1.0 / tp if tp > 0 else 0.0
    inv_tc = 1.0 / tc if tc > 0 else 0.0
    inv_tf = 1.0 / tf if tf > 0 else 0.0

    def limit_params(raw: float | None) -> tuple[float, float]:
        if not raw:
            return 0.0, 0.0
        limit = float(raw)
        # 旧版：threshold = limit*0.98；base = max(limit, 1.0)；50*(excess/base)^2
        return limit * 0.98, 1.0 / max(limit, 1.0)

    sodium_threshold, sodium_inv_base = limit_params(limits.get("sodium_mg"))
    sugar_threshold, sugar_inv_base = limit_params(limits.get("added_sugar_g"))
    purine_threshold, purine_inv_base = limit_params(limits.get("purine_mg"))
    fat_threshold, fat_inv_base = limit_params(limits.get("fat_g"))

    # 每餐约束系数（常量提到闭包外，热循环只做乘法）。
    diab_ceiling = DIABETES_MEAL_GL_PLAN_MAX - 0.5
    diab_coef = 45.0 / (DIABETES_MEAL_GL_PLAN_MAX ** 2)
    sugar_meal_coef = 12.0 / 100.0
    sodium_meal_coef = 40.0 / 360000.0
    gout_meal_coef = 30.0 / 40000.0
    fat_meal_coef = 18.0 / 625.0

    macro_entries = tuple((entry[0], entry[1], entry[2], entry[3]) for entry in entries)
    need_sodium = has_hypertension or bool(sodium_inv_base)
    need_sugar = has_diabetes or bool(sugar_inv_base)
    need_purine = has_gout or bool(purine_inv_base)
    sodium_entries = tuple(entry[4] for entry in entries) if need_sodium else ()
    sugar_entries = tuple(entry[5] for entry in entries) if need_sugar else ()
    purine_entries = tuple(entry[6] for entry in entries) if need_purine else ()
    diabetes_entries = tuple((entry[2], entry[7], entry[8]) for entry in entries) if has_diabetes else ()
    fat_entries = tuple(entry[3] for entry in entries) if has_hyperlipidemia else ()

    def score(portions: list[float]) -> float:
        kcal = protein = carbs = fat = 0.0
        for (ek, ep, ec, ef), portion in zip(macro_entries, portions, strict=True):
            kcal += ek * portion
            protein += ep * portion
            carbs += ec * portion
            fat += ef * portion

        value = 0.0
        if has_diabetes:
            # 规划护栏与 evaluate_meal 的教育提醒阈值分开：这里只把每餐估算 GL 压到 ≤ 40；
            # 已知 GI 用 GL，未知 GI 用“餐碳水 ≤ 40 g”的保守等价约束。
            for (ec, gi, gl), portion in zip(diabetes_entries, portions, strict=True):
                meal_carbs = ec * portion
                meal_gl = float(gl) * portion if (gi is not None and gl is not None) else meal_carbs
                excess = meal_gl - diab_ceiling
                if excess > 0.0:
                    value += diab_coef * excess * excess

        sodium = 0.0
        if need_sodium:
            for es, portion in zip(sodium_entries, portions, strict=True):
                meal_sodium = es * portion
                sodium += meal_sodium
                if has_hypertension and meal_sodium > 590.0:
                    excess_sodium = meal_sodium - 590.0
                    value += sodium_meal_coef * excess_sodium * excess_sodium

        sugar = 0.0
        if need_sugar:
            for esu, portion in zip(sugar_entries, portions, strict=True):
                meal_sugar = esu * portion
                sugar += meal_sugar
                if has_diabetes and meal_sugar > 9.5:
                    excess_sugar = meal_sugar - 9.5
                    value += sugar_meal_coef * excess_sugar * excess_sugar

        purine = 0.0
        if need_purine:
            for epu, portion in zip(purine_entries, portions, strict=True):
                meal_purine = epu * portion
                purine += meal_purine
                if has_gout and meal_purine > 195.0:
                    excess_purine = meal_purine - 195.0
                    value += gout_meal_coef * excess_purine * excess_purine

        if has_hyperlipidemia:
            for ef, portion in zip(fat_entries, portions, strict=True):
                meal_fat = ef * portion
                if meal_fat > 24.5:
                    excess_fat = meal_fat - 24.5
                    value += fat_meal_coef * excess_fat * excess_fat

        # 目标贴近度（内联 _rel_sq）。
        if inv_tk:
            dk = (kcal - tk) * inv_tk
            value += 3.2 * dk * dk
        if inv_tp:
            dp = (protein - tp) * inv_tp
            value += 4.5 * dp * dp
        if inv_tc:
            dc = (carbs - tc) * inv_tc
            value += 2.6 * dc * dc
        if inv_tf:
            df = (fat - tf) * inv_tf
            value += 2.8 * df * df

        # 超出可接受误差的尾部再加权，驱动搜索落到目标 ± 容差附近。
        if inv_tk:
            excess = abs(kcal - tk) * inv_tk - 0.08
            if excess > 0.0:
                value += 8.0 * excess * excess
        if inv_tp:
            excess = abs(protein - tp) * inv_tp - 0.05
            if excess > 0.0:
                value += 10.0 * excess * excess
        if inv_tc:
            excess = abs(carbs - tc) * inv_tc - 0.12
            if excess > 0.0:
                value += 7.0 * excess * excess
        if inv_tf:
            excess = abs(fat - tf) * inv_tf - 0.12
            if excess > 0.0:
                value += 7.0 * excess * excess

        # 整日上限（内联 daily_penalty）。
        if sodium_inv_base:
            excess = sodium - sodium_threshold
            if excess > 0.0:
                excess *= sodium_inv_base
                value += 50.0 * excess * excess
        if sugar_inv_base:
            excess = sugar - sugar_threshold
            if excess > 0.0:
                excess *= sugar_inv_base
                value += 50.0 * excess * excess
        if purine_inv_base:
            excess = purine - purine_threshold
            if excess > 0.0:
                excess *= purine_inv_base
                value += 50.0 * excess * excess
        if fat_inv_base:
            excess = fat - fat_threshold
            if excess > 0.0:
                excess *= fat_inv_base
                value += 50.0 * excess * excess
        return value

    return score

def _plan_penalty(
    chosen: list[dict[str, Any]],
    portions: list[float],
    targets: dict[str, float],
    limits: dict[str, float | None],
    tags: set[str],
) -> float:
    """联合目标：宏量贴近目标 + 每餐/整日慢病上限；用于坐标下降而不是只拉蛋白质。"""
    return _build_penalty_scorer(chosen, targets, limits, tags)(portions)


def _optimize_portions(
    chosen: list[dict[str, Any]],
    starts: list[list[float]],
    targets: dict[str, float],
    limits: dict[str, float | None],
    tags: set[str],
    *,
    max_passes: int = 6,
    refine: bool = True,
) -> tuple[list[float], float]:
    """在 0.5–3.0 份内对已选菜做坐标下降，联合收敛热量/三大营养素与慢病上限。

    每个坐标上的目标函数是平方残差与平方铰链约束之和（凸函数），用黄金分割
    直接求极小点，比逐点网格打分少约一半评估次数，且精度高于原 0.01 份网格。
    """
    score = _build_penalty_scorer(chosen, targets, limits, tags)
    iterations = 18 if refine else 12
    golden = (5 ** 0.5 - 1) / 2

    def descend(start: list[float]) -> tuple[list[float], float]:
        p = [max(0.5, min(3.0, float(value))) for value in start]
        for _ in range(max(1, int(max_passes))):
            changed = False
            pass_start_score = score(p)
            for index in range(len(p)):
                original = p[index]
                best_x, best_s = original, score(p)
                left, right = 0.5, 3.0
                probe_left = right - golden * (right - left)
                probe_right = left + golden * (right - left)
                p[index] = probe_left
                score_left = score(p)
                p[index] = probe_right
                score_right = score(p)
                for _ in range(iterations):
                    if score_left < score_right:
                        right = probe_right
                        probe_right, score_right = probe_left, score_left
                        probe_left = right - golden * (right - left)
                        p[index] = probe_left
                        score_left = score(p)
                    else:
                        left = probe_left
                        probe_left, score_left = probe_right, score_right
                        probe_right = left + golden * (right - left)
                        p[index] = probe_right
                        score_right = score(p)
                p[index] = original
                if score_left <= score_right:
                    candidate_x, candidate_s = probe_left, score_left
                else:
                    candidate_x, candidate_s = probe_right, score_right
                if candidate_s < best_s - 1e-12:
                    best_x, best_s = candidate_x, candidate_s
                if abs(best_x - original) > 0.001:
                    p[index] = best_x
                    changed = True
            if not changed or pass_start_score - score(p) < 1e-9:
                break
        return p, score(p)

    best_p, best_score = [1.0] * len(chosen), float("inf")
    for start in starts:
        candidate_p, candidate_score = descend(start)
        if candidate_score < best_score:
            best_p, best_score = candidate_p, candidate_score
    return best_p, best_score


def _macro_errors(totals: dict[str, float], targets: dict[str, float]) -> dict[str, float]:
    return {
        key: round((float(totals.get(key) or 0) - float(targets.get(key) or 0)) / max(float(targets.get(key) or 0), 1.0) * 100, 1)
        for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g")
    }


def _macro_tolerances_ok(totals: dict[str, float], targets: dict[str, float]) -> bool:
    """餐单“达标”的唯一宏量口径：热量 ±10%、蛋白 ±5%、碳水 ±12%、脂肪 ±12%。"""
    return all(
        float(totals.get(key) or 0) > 0
        and abs(float(totals.get(key) or 0) - float(targets.get(key) or 0)) / max(float(targets.get(key) or 0), 1.0) <= tolerance
        for key, tolerance in (
            ("calories_kcal", 0.10), ("protein_g", 0.05), ("carbs_g", 0.12), ("fat_g", 0.12),
        )
    )


def _build_plan_entry(
    choice: dict[str, Any], portion: float, *, user: User, goal: str, goal_label: str,
) -> dict[str, Any]:
    row = choice["row"]
    meta = choice["meta"]
    entry = _meal_entry(row, choice["slot"], choice["target_kcal"], goal, goal_label)
    _set_meal_portions(entry, portion)
    actual_p = float(entry["recipe_servings"])
    gi = meta.get("gi_value")
    entry["estimated_gi"] = gi
    entry["estimated_gl"] = estimate_meal_gl(entry["carbs_g"], gi)
    entry["sodium_mg"] = round(float(meta["sodium_mg"]) * actual_p, 1)
    entry["added_sugar_g"] = round(float(meta["added_sugar_g"]) * actual_p, 1)
    entry["purine_mg"] = round(float(meta["purine_mg"]) * actual_p, 1)
    entry["purine_level"] = meta["purine_level"]
    entry["fiber_g"] = round(float(meta["fiber_g"]) * actual_p, 1)
    if user.chronic_tags:
        meal_metrics = {
            "calories_kcal": float(entry["calories_kcal"]), "protein_g": float(entry["protein_g"]),
            "carbs_g": float(entry["carbs_g"] or 0.0), "fat_g": float(entry["fat_g"] or 0.0),
            "fiber_g": entry["fiber_g"], "added_sugar_g": entry["added_sugar_g"],
            "sodium_mg": entry["sodium_mg"], "purine_mg": entry["purine_mg"],
            "gi_value": gi, "purine_level": entry["purine_level"],
        }
        entry["chronic_flags"] = evaluate_meal(user, meal_metrics, meal_metrics)
    else:
        entry["chronic_flags"] = []
    return entry


def _meal_entry(row: dict[str, Any], slot: str, target_kcal: float, goal: str, goal_label: str) -> dict[str, Any]:
    recipe: Recipe = row["recipe"]
    tier = _tier(row, goal)
    portions = _portion_for(recipe, target_kcal)
    return {
        "slot": slot,
        "slot_label": MEAL_SLOTS.get(slot, {}).get("label", SLOT_LABELS.get(slot, slot)),
        "target_kcal": round(target_kcal),
        "tier": "favorite" if tier == 0 else "similar" if tier == 1 else "general",
        "tier_label": _tier_label(tier, goal_label),
        "reason": row.get("reason") or _tier_label(tier, goal_label),
        "recipe_id": recipe.id,
        "title": recipe.title,
        "description": recipe.description,
        "calories_per_serving_kcal": recipe.calories_kcal,
        "protein_per_serving_g": recipe.protein_g,
        "carbs_per_serving_g": recipe.carbs_g,
        "fat_per_serving_g": recipe.fat_g,
        "recipe_servings": portions,
        "calories_kcal": round((recipe.calories_kcal or 0) * portions),
        "protein_g": round((recipe.protein_g or 0) * portions, 1),
        "carbs_g": None if recipe.carbs_g is None else round(recipe.carbs_g * portions, 1),
        "fat_g": None if recipe.fat_g is None else round(recipe.fat_g * portions, 1),
        "time_minutes": recipe.time_minutes,
        "difficulty": recipe.difficulty,
        "tags": list(recipe.tags or []),
        "flavor_tags": list(recipe.flavor_tags or []),
        "cuisine": recipe.cuisine,
        "meal_scenes": list(recipe.meal_scenes or []),
        "is_favorite": bool(row.get("is_favorite")),
    }


def _advice(user: User, goal: str, targets: dict[str, Any]) -> list[str]:
    activity = ACTIVITY_LABELS.get(user.activity_level or "", "当前活动量")
    advice = [
        f"按档案里的活动量「{activity}」估算，先按餐单的参考份量吃；训练日也不要额外堆高热量的补剂或油炸食物。",
        "练前 1 到 2 小时吃易消化的主食和少量蛋白，别吃太油；练后 1 到 2 小时内安排一份高蛋白正餐，配主食和蔬菜。",
        f"全天蛋白质参考目标是 {targets['protein_target_g']} g，分散到 3 到 4 餐更轻松，不需要一餐全吃完。",
    ]
    if goal in {"lose_fat", "lose_weight"}:
        advice.append("减脂靠适度热量缺口，不用跳过某一餐或只吃蔬菜；如果连续不适、头晕或心慌，先停止并咨询专业人员。")
    elif goal in {"gain_muscle", "gain_weight"}:
        advice.append("增肌 / 增重不是靠一顿大吃；把主食、蛋白质和蔬菜分到每餐，训练后的那一餐别空腹硬扛。")
    else:
        advice.append("没有运动经验时从低强度开始，逐步增加；饮食和训练都不要突然加量。")
    if getattr(user, "fitness_scene", None) == "home":
        advice.append("居家训练后没有马上吃饭也没关系，在 1 到 2 小时内安排正餐即可。")
    elif getattr(user, "fitness_scene", None) == "gym":
        advice.append("去健身房前先吃点主食，别空腹做大重量训练；补水按口渴和出汗量调整。")
    if targets.get("adjusted_to_safety_floor"):
        advice.append("你的热量目标已按现有安全下限调整，不建议再自行压低热量，建议咨询注册营养师。")
    advice.append("以上为通用健身饮食参考，不构成医疗诊断或治疗方案；特殊疾病、孕期、术后或用药期间请遵医嘱。")
    return advice


def _collect_shopping(meals: list[dict[str, Any]], recipes_by_id: dict[int, Recipe], pantry_names: list[str]) -> dict[str, Any]:
    totals: dict[tuple[str, str], float] = {}
    approximate: dict[str, str] = {}
    sources: dict[str, list[str]] = {}
    for meal in meals:
        recipe = recipes_by_id[int(meal["recipe_id"])]
        scaled = scale_recipe(recipe, float(recipe.servings or 1) * float(meal["recipe_servings"]))
        for row in scaled["ingredients"]:
            name = row["name"]
            amount = row["scaled_amount"]
            sources.setdefault(name, [])
            if recipe.title not in sources[name]:
                sources[name].append(recipe.title)
            match = re.match(r"^(\d+(?:\.\d+)?)\s*(.*)$", amount)
            if row["scalable"] and match:
                unit = match.group(2).strip() or "份"
                key = (name, unit)
                totals[key] = totals.get(key, 0.0) + float(match.group(1))
            else:
                approximate[name] = amount
    have = {str(name).strip().lower() for name in pantry_names if str(name).strip()}
    items: list[dict[str, Any]] = []
    for (name, unit), quantity in totals.items():
        text = f"{round(quantity, 2):g}"
        items.append({
            "name": name,
            "amount": text,
            "unit": unit,
            "in_pantry": name.lower() in have,
            "source_recipes": sources.get(name, []),
        })
    for name, amount in approximate.items():
        if any(item["name"] == name for item in items):
            continue
        items.append({
            "name": name,
            "amount": amount,
            "unit": "",
            "in_pantry": name.lower() in have,
            "source_recipes": sources.get(name, []),
        })
    items.sort(key=lambda item: (item["in_pantry"], item["name"]))
    return {
        "items": items,
        "need_to_buy": [item["name"] for item in items if not item["in_pantry"]],
        "already_at_home": [item["name"] for item in items if item["in_pantry"]],
    }


def _build_fitness_meal_plan_core(
    session: Session,
    user: User,
    *,
    scope: str = "day",
    meal_type: str | None = None,
    day_type: str | None = None,
    variant: int = 0,
    _options_cache: dict[tuple[str, float], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """生成单日或单餐健身搭配，包含层级理由、份量营养和采购清单。"""
    if scope not in {"day", "meal"}:
        raise FitnessPlanError("scope 只能是 day 或 meal")
    chronic_fitness = bool(user.chronic_tags) and profile_direction(user) == "fitness"
    # 慢病和健身并存时先采用维持期安全基线，不默认给增肌盈余/减脂赤字；
    # 个体化运动营养目标由医生/注册营养师确认后再调。
    planning_user = user.model_copy(update={"goal": "maintain"}) if chronic_fitness else user
    targets = targets_for_user(planning_user)
    if targets is None:
        raise FitnessPlanError("先完善健身档案里的性别、年龄、身高、体重和活动量，再生成餐单")
    context = (
        build_nutrition_context(planning_user, goal_override="maintain")
        if chronic_fitness else build_nutrition_context(planning_user)
    )
    if context.daily_calorie_target is None:
        raise FitnessPlanError("当前档案还不能计算热量目标，请先完善身体档案")
    plan_day_type: str | None = None
    if day_type is not None and profile_direction(user) == "fitness":
        try:
            day_targets = targets_for_day_type(planning_user, day_type)
        except ValueError as exc:
            raise FitnessPlanError(str(exc)) from exc
        if day_targets is not None:
            plan_day_type = str(day_targets.get("day_type") or day_type)
            kcal = int(day_targets["calorie_target_kcal"])
            context = replace(
                context,
                daily_calorie_target=kcal,
                protein_target_g=int(day_targets["protein_target_g"]),
                fat_target_g=int(day_targets.get("fat_target_g") or 0),
                carbs_target_g=int(day_targets.get("carbs_target_g") or 0),
                meal_kcal_min=max(120, round(kcal * 0.25)),
                meal_kcal_max=max(160, round(kcal * 0.35)),
            )
    if "type2_diabetes" in (user.chronic_tags or []):
        # 糖尿病不是只“避开高 GI”：整日碳水总量/分布也需保守收敛，避免只调蛋白造成热量过低。
        base_kcal = float(context.daily_calorie_target or 0)
        if base_kcal > 0:
            hyperlipidemia = "hyperlipidemia" in (user.chronic_tags or [])
            if profile_direction(user) == "fitness":
                # 糖尿病与健身并存也按糖尿病医学营养的宏量范围配比（蛋白质 15%–20% 供能、
                # 脂肪 25%–30%）：沿用维持期安全热量，但不再沿用仅 12%–13% 供能的低蛋白高碳模板。
                protein_g = max(float(context.protein_target_g or 0), round(base_kcal * 0.19 / 4.0))
                fat_ratio = 0.25 if hyperlipidemia else 0.30
            else:
                protein_g = max(float(context.protein_target_g or 0), round(base_kcal * 0.19 / 4.0))
                fat_ratio = 0.25 if hyperlipidemia else 0.36
            fat_g = float(round(base_kcal * fat_ratio / 9.0))
            if hyperlipidemia:
                # 合并高脂血症时脂肪目标还须服从 day_limits 的每日上限（以用户原始目标计算），避免目标本身不可达。
                fat_cap = day_limits(user).get("fat_g")
                if fat_cap:
                    fat_g = min(float(fat_g), float(fat_cap))
            carbs_g = max(50.0, round((base_kcal - protein_g * 4.0 - fat_g * 9.0) / 4.0))
            context = replace(
                context,
                protein_target_g=round(protein_g),
                fat_target_g=int(fat_g),
                carbs_target_g=round(carbs_g),
            )
    if (
        "hyperlipidemia" in (user.chronic_tags or [])
        and "type2_diabetes" not in (user.chronic_tags or [])
        and profile_direction(user) == "fitness"
    ):
        # 高脂血症合并健身：蛋白质按 15%–20% 供能下限、脂肪 25% 供能且不超过每日上限，其余给碳水；
        # 不再沿用 1.2 g/kg 的低蛋白（约 12% 供能）+ 63% 供能高碳模板。
        base_kcal = float(context.daily_calorie_target or 0)
        if base_kcal > 0:
            protein_g = max(float(context.protein_target_g or 0), round(base_kcal * 0.19 / 4.0))
            fat_cap = day_limits(user).get("fat_g")
            fat_g = float(round(base_kcal * 0.25 / 9.0))
            if fat_cap:
                fat_g = min(float(fat_g), float(fat_cap))
            carbs_g = max(50.0, round((base_kcal - protein_g * 4.0 - fat_g * 9.0) / 4.0))
            context = replace(
                context,
                protein_target_g=round(protein_g),
                fat_target_g=int(fat_g),
                carbs_target_g=round(carbs_g),
            )
    goal = "maintain" if chronic_fitness else (user.goal or "maintain")
    goal_label = GOAL_LABELS.get(goal, goal)
    profile = build_favorite_profile(session, user.id or 0)
    # 只使用当前用户看得到的菜谱；推荐排序保留收藏画像 / 口味画像信息。
    recipes = list(
        session.exec(
            select(Recipe).where(
                col(Recipe.owner_id).is_(None) | (col(Recipe.owner_id) == user.id)
            )
        ).all()
    )
    prefer_hq = bool(getattr(user, "prefer_high_quality_protein", True))
    recommend_key = (
        goal,
        tuple(user.taste_prefs or []),
        tuple(user.allergens or []),
        tuple(context.avoid_terms),
        json.dumps(profile, ensure_ascii=False, sort_keys=True, default=str),
        prefer_hq,
        tuple(int(recipe.id or 0) for recipe in recipes),
    )
    recommend_cache = session.info.setdefault("_fitness_recommendation_rows", {})
    rows = recommend_cache.get(recommend_key)
    if rows is None:
        rows = recommend_recipes(
            recipes,
            [],
            limit=max(1, len(recipes)),
            goal=goal,
            taste_prefs=list(user.taste_prefs or []),
            exclude_allergens=list(user.allergens or []),
            exclude_ingredient_terms=list(context.avoid_terms),
            favorite_recipe_ids=profile["favorite_ids"],
            favorite_profile=profile,
            prefer_high_quality_protein=prefer_hq,
            diversify=False,
        )
        recommend_cache[recommend_key] = rows
    metrics_by_id: dict[int, dict[str, Any]] = {}
    allowed_rows: list[dict[str, Any]] = []
    for row in rows:
        recipe = row["recipe"]
        if recipe.id is None:
            continue
        rid = int(recipe.id)
        profile_cache = session.info.setdefault("_fitness_dish_profiles", {})
        cache_key = (
            rid, float(recipe.calories_kcal or 0), float(recipe.protein_g or 0),
            recipe.carbs_g, recipe.fat_g,
        )
        profile = profile_cache.get(cache_key)
        if profile is None:
            profile = estimate_dish_profile(
                session, recipe.title or "",
                calories_kcal=float(recipe.calories_kcal or 0), protein_g=float(recipe.protein_g or 0),
                carbs_g=recipe.carbs_g, fat_g=recipe.fat_g,
            )
            profile_cache[cache_key] = profile
        metrics_by_id[rid] = _recipe_metrics(recipe, profile)
        if user.chronic_tags:
            flags = recipe_risk_flags(session, user, recipe, profile=profile)
            if _recipe_blocked_for_user(session, user, recipe, profile=profile, flags=flags):
                continue
        allowed_rows.append(row)
    by_id = {int(row["recipe"].id): row for row in allowed_rows if row["recipe"].id is not None}
    recipes_by_id = {int(recipe.id): recipe for recipe in recipes if recipe.id is not None}

    if scope == "meal":
        if meal_type not in MEAL_SLOTS:
            raise FitnessPlanError("单餐的 meal_type 可选：早餐、午餐、晚餐、加餐、练前餐、练后餐、日常正餐")

    def _options_for_slot(slot: str, share: float) -> list[dict[str, Any]]:
        cache_key = (slot, share)
        base_options = _options_cache.get(cache_key) if _options_cache is not None else None
        if base_options is not None:
            options = list(base_options)
            if variant and len(options) > 1:
                if variant == 1:
                    shift = 1 % len(options)
                    return options[shift:] + options[:shift]
                head = list(options[:12])
                random.Random(20261221 + variant).shuffle(head)
                return head + options[12:]
            return options
        target_kcal = float(context.daily_calorie_target or 0) * share
        target_protein = float(context.protein_target_g or 0) * share
        target_carbs = float(context.carbs_target_g or 0) * share
        target_fat = float(context.fat_target_g or 0) * share
        options: list[dict[str, Any]] = []
        for recipe_id, row in by_id.items():
            fit = _slot_fit(row["recipe"], slot)
            if fit <= 0.05:
                continue
            options.append({
                "row": row, "slot": slot, "share": share, "fit": fit,
                "target_kcal": target_kcal,
                "meta": metrics_by_id[recipe_id],
            })
        options.sort(
            key=lambda option: (
                _tier(option["row"], goal),
                -option["fit"],
                -_macro_score(
                    option["row"]["recipe"], target_kcal,
                    target_protein, target_carbs, target_fat,
                ),
                -float(option["row"].get("protein_fit") or 0),
                -float(option["row"].get("goal_fit") or 0),
                -float(option["row"].get("profile_fit") or 0),
                -float(option["row"]["recipe"].tasty_score or 0),
                option["row"]["recipe"].id or 0,
            )
        )
        well_fitted = [option for option in options if option["fit"] >= 0.7]
        if well_fitted:
            options = well_fitted
        if _options_cache is not None:
            _options_cache[cache_key] = list(options)
        if variant and len(options) > 1:
            if variant == 1:
                # variant=1 是默认入口的确定性快速通道：保持单次循环移位（实测 32 个慢病日
                # 组合中 31 个可快速达标；剩下 1 个正是训练日回退样例）。
                shift = 1 % len(options)
                options = options[shift:] + options[:shift]
            else:
                # 旧版循环移位在候选数少时很快重复（例如 4 个候选只在 4 种排列间循环），
                # 导致周计划需要扫到 variant=40+ 才凑齐 7 个互异达标日。这里对前 12 个
                # 高质量候选做固定种子的确定性洗牌：仍然是可复现的候选顺序，不改变
                # 任何达标/安全阈值，只增加可达的不同组合、减少周计划扫描次数。
                head = list(options[:12])
                random.Random(20261221 + variant).shuffle(head)
                options = head + options[12:]
        return options

    tags = set(user.chronic_tags or [])
    selected: list[dict[str, Any]] = []
    if scope == "meal":
        assert meal_type is not None
        options = _options_for_slot(meal_type, float(MEAL_SLOTS[meal_type]["share"]))
        if not options:
            raise FitnessPlanError("暂时没有符合当前目标和饮食限制的餐食，请放宽条件或补充菜谱")
        picked: dict[str, Any] | None = None
        picked_portion = 0.0
        for option in options:
            meta = option["meta"]
            portion = float(_portion_for(option["row"]["recipe"], option["target_kcal"]))
            if "type2_diabetes" in tags:
                gl_cap = _max_portion_for_diabetes_gl(meta)
                if gl_cap is None:
                    continue
                portion = min(max(portion, 0.5), gl_cap)
            if "hypertension" in tags and meta["sodium_mg"] > 0:
                max_portion = 590.0 / float(meta["sodium_mg"])
                if max_portion < 0.5:
                    continue
                portion = min(portion, max_portion)
            if "gout" in tags and meta["purine_mg"] > 0:
                max_portion = 195.0 / float(meta["purine_mg"])
                if max_portion < 0.5:
                    continue
                portion = min(portion, max_portion)
            if "hyperlipidemia" in tags and meta["fat_g"] > 0:
                max_portion = 24.5 / float(meta["fat_g"])
                if max_portion < 0.5:
                    continue
                portion = min(portion, max_portion)
            if "type2_diabetes" in tags and meta["added_sugar_g"] > 0:
                max_portion = 9.5 / float(meta["added_sugar_g"])
                if max_portion < 0.5:
                    continue
                portion = min(portion, max_portion)
            final_portion = max(0.5, min(3.0, round(portion, 2)))
            if "type2_diabetes" in tags and not _diabetes_gl_within_guardrail(meta, final_portion):
                continue
            picked, picked_portion = option, final_portion
            break
        if picked is None:
            # 没有完全满足单餐约束的菜时，不伪装成无风险：明确告知无可行单餐。
            raise FitnessPlanError("当前菜谱库里没有满足你的过敏原与慢病单餐限制的菜，请补充菜谱或咨询注册营养师")
        selected = [_build_plan_entry(picked, picked_portion, user=user, goal=goal, goal_label=goal_label)]
        plan_checks: dict[str, Any] = {
            "protein_within_5pct": True,
            "target_achieved": True,
            "macros_target_achieved": True,
            "partial": False,
            "overall_status": "fully_achieved",
        }
        health_warnings: list[dict[str, Any]] = []
    else:
        scheduled = plan_day_type == "training"
        slot_shares = (
            list(TRAINING_DAY_SLOTS)
            if scheduled
            else [(slot, float(MEAL_SLOTS[slot]["share"])) for slot in DAY_SLOTS]
        )
        slot_options = []
        for slot, share in slot_shares:
            options = _options_for_slot(slot, share)
            if options:
                slot_options.append(options)
        if not slot_options:
            raise FitnessPlanError("暂时没有符合当前目标和饮食限制的餐单，请放宽条件或补充菜谱")
        chosen: list[dict[str, Any]] = []
        initial_used: set[int] = set()
        active_slot_options: list[list[dict[str, Any]]] = []
        for options in slot_options:
            pick = next(
                (option for option in options if int(option["row"]["recipe"].id) not in initial_used),
                None,
            )
            if pick is None:
                continue
            chosen.append(pick)
            active_slot_options.append(options)
            initial_used.add(int(pick["row"]["recipe"].id))
        if not chosen:
            raise FitnessPlanError("暂时没有不重复且符合目标和饮食限制的餐单，请补充菜谱或放宽条件")
        targets4 = {
            "calories_kcal": float(context.daily_calorie_target or 0),
            "protein_g": float(context.protein_target_g or 0),
            "carbs_g": float(context.carbs_target_g or 0),
            "fat_g": float(context.fat_target_g or 0),
        }
        limits = day_limits(user)

        def _totals_for(choice_list: list[dict[str, Any]], p: list[float]) -> dict[str, float]:
            result = {key: 0.0 for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "sodium_mg", "added_sugar_g", "purine_mg")}
            for item, portion in zip(choice_list, p, strict=True):
                for key in result:
                    result[key] += float(item["meta"].get(key) or 0.0) * float(portion)
            return result

        def _acceptable(choice_list: list[dict[str, Any]], p: list[float]) -> bool:
            total = _totals_for(choice_list, p)
            if not _macro_tolerances_ok(total, targets4):
                return False
            for limit_key, total_key in (
                ("sodium_mg", "sodium_mg"), ("added_sugar_g", "added_sugar_g"),
                ("purine_mg", "purine_mg"), ("fat_g", "fat_g"),
            ):
                limit_value = limits.get(limit_key)
                if limit_value is not None and total[total_key] > float(limit_value):
                    return False
            if "type2_diabetes" in tags:
                for item, portion in zip(choice_list, p, strict=True):
                    if not _diabetes_gl_within_guardrail(item["meta"], portion):
                        return False
            return True

        starts = [
            [float(_portion_for(item["row"]["recipe"], item["target_kcal"])) for item in chosen],
            [1.0] * len(chosen),
        ]
        best_portions, best_penalty = _optimize_portions(
            chosen, starts, targets4, limits, tags
        )
        # 初始贪心+份数下降若没进容差，有限地尝试逐槽替换（每槽 Top 10 候选、两轮）。
        if not _acceptable(chosen, best_portions):
            for _ in range(2 if variant == 0 else 1):
                improved = False
                for index, options in enumerate(active_slot_options):
                    used_ids = {int(item["row"]["recipe"].id) for j, item in enumerate(chosen) if j != index}
                    for alternative in options[1:_ALT_SEARCH_CANDIDATES + 1]:
                        alt_id = int(alternative["row"]["recipe"].id)
                        if alt_id in used_ids or alt_id == int(chosen[index]["row"]["recipe"].id):
                            continue
                        trial = list(chosen)
                        trial[index] = alternative
                        trial_p, trial_score = _optimize_portions(
                            trial,
                            [best_portions],
                            targets4,
                            limits,
                            tags,
                            max_passes=_ALT_SEARCH_PASSES,
                            refine=False,
                        )
                        if trial_score < best_penalty - 1e-7:
                            chosen, best_portions, best_penalty = trial, trial_p, trial_score
                            improved = True
                            if _acceptable(chosen, best_portions):
                                break
                    if _acceptable(chosen, best_portions):
                        break
                if not improved or _acceptable(chosen, best_portions):
                    break
        if not _acceptable(chosen, best_portions) and variant == 0:
            # 快速通道：variant=1 只做一轮确定性逐槽替换，不做昂贵的随机重启。
            # 实测 32 个慢病日组合中 31 个可在此快速达标（剩下的正是高血压健身训练日回退样例）；
            # 先尝试它，避免默认入口在可快速求解的组合上进入数百次随机搜索。
            try:
                alternate = _build_fitness_meal_plan_core(
                    session, user, scope=scope, meal_type=meal_type, day_type=day_type, variant=1
                )
            except FitnessPlanError:
                alternate = None
            if alternate is not None:
                alternate_checks = alternate.get("plan_checks", {})
                if alternate_checks.get("target_achieved") and not alternate_checks.get("partial"):
                    return alternate

        if (
            not _acceptable(chosen, best_portions)
            and variant == 0
            and not (scheduled and user.chronic_tags)
        ):
            # 新增候选会改变贪心起点，单槽替换仍可能卡在局部最优；用固定种子做候选组合重启，
            # 只接受满足同一套阈值/上限的可行解，不放松任何容差。
            rng = random.Random(20261221)
            for _ in range(_DAILY_RESTART_TRIALS):
                trial_chosen: list[dict[str, Any]] = []
                used_recipe_ids: set[int] = set()
                for options in active_slot_options:
                    pool = [
                        option for option in options[:12]
                        if int(option["row"]["recipe"].id) not in used_recipe_ids
                    ]
                    if not pool:
                        break
                    pick = pool[rng.randrange(len(pool))]
                    trial_chosen.append(pick)
                    used_recipe_ids.add(int(pick["row"]["recipe"].id))
                if len(trial_chosen) != len(active_slot_options):
                    continue
                start_guess = [
                    float(_portion_for(option["row"]["recipe"], option["target_kcal"]))
                    for option in trial_chosen
                ]
                restart_starts: list[list[float]] = []
                if "guess" in _DAILY_RESTART_STARTS:
                    restart_starts.append(start_guess)
                if "ones" in _DAILY_RESTART_STARTS:
                    restart_starts.append([1.0] * len(trial_chosen))
                restart_options: dict[str, int] = {}
                if _DAILY_RESTART_PASSES is not None:
                    restart_options["max_passes"] = _DAILY_RESTART_PASSES
                trial_p, trial_score = _optimize_portions(
                    trial_chosen,
                    restart_starts,
                    targets4,
                    limits,
                    tags,
                    refine=_DAILY_RESTART_REFINE,
                    **restart_options,
                )
                if _acceptable(trial_chosen, trial_p):
                    chosen, best_portions, best_penalty = trial_chosen, trial_p, trial_score
                    break
                if trial_score < best_penalty - 1e-7:
                    chosen, best_portions, best_penalty = trial_chosen, trial_p, trial_score
        selected = [
            _build_plan_entry(item, portion, user=user, goal=goal, goal_label=goal_label)
            for item, portion in zip(chosen, best_portions, strict=True)
        ]
        actual_total = {
            "calories_kcal": sum(int(item["calories_kcal"]) for item in selected),
            "protein_g": round(sum(float(item["protein_g"]) for item in selected), 1),
            "carbs_g": round(sum(float(item["carbs_g"] or 0) for item in selected), 1),
            "fat_g": round(sum(float(item["fat_g"] or 0) for item in selected), 1),
            "sodium_mg": round(sum(float(item["sodium_mg"]) for item in selected), 1),
            "added_sugar_g": round(sum(float(item["added_sugar_g"]) for item in selected), 1),
            "purine_mg": round(sum(float(item["purine_mg"]) for item in selected), 1),
        }
        health_warnings = evaluate_day_totals(user, actual_total)
        if any(flag.get("level") == "danger" for flag in health_warnings):
            codes = "、".join(str(flag.get("title") or flag.get("code")) for flag in health_warnings)
            raise FitnessPlanError(f"当前菜谱库无法生成满足你的慢病日上限的餐单（{codes}）；请补充菜谱或咨询注册营养师。")
        macro_errors = _macro_errors(actual_total, targets4)
        target_achieved = (
            abs(macro_errors["calories_kcal"]) <= 10.0
            and abs(macro_errors["protein_g"]) <= 5.0
            and abs(macro_errors["carbs_g"]) <= 12.0
            and abs(macro_errors["fat_g"]) <= 12.0
        )
        plan_checks = {
            "protein_within_5pct": abs(macro_errors["protein_g"]) <= 5.0,
            "target_achieved": target_achieved,
            "macros_target_achieved": target_achieved,
            "macro_errors_pct": macro_errors,
            "partial": bool(user.chronic_tags and not target_achieved),
            "overall_status": (
                "fully_achieved" if target_achieved
                else ("target_not_achieved" if user.chronic_tags else "not_achieved")
            ),
        }
        if user.chronic_tags and not target_achieved:
            # 安全上限已全部通过，但宏量目标未落在容差内：保留为带明确 partial 标记的安全基线参考，
            # 不把部分方案当达标，避免高能量健身+慢病用户完全没有可用参考。
            health_warnings.append({
                "code": "target_not_achieved",
                "level": "warning",
                "tag": "general",
                "title": "未完全达到全天目标（安全基线参考）",
                "message": (
                    f"在满足过敏原与慢病上限的前提下，实际约 {actual_total['calories_kcal']} kcal、"
                    f"蛋白 {actual_total['protein_g']} g，目标 {round(targets4['calories_kcal'])} kcal、"
                    f"蛋白 {round(targets4['protein_g'])} g；这是安全的部分方案，不是完整达标餐单，"
                    "请补充更多合适菜谱或咨询注册营养师。"
                ),
            })

    if not selected:
        raise FitnessPlanError("暂时没有符合当前目标和饮食限制的菜，请放宽条件或补充菜谱")

    if "type2_diabetes" in (user.chronic_tags or []):
        for meal in selected:
            gl = meal.get("estimated_gl")
            within_guardrail = (
                float(gl) <= DIABETES_MEAL_GL_PLAN_MAX if gl is not None
                else float(meal.get("carbs_g") or 0.0) <= DIABETES_MEAL_GL_PLAN_MAX
            )
            if not within_guardrail:
                raise FitnessPlanError(
                    "当前菜谱库无法生成每餐估算 GL 均不超过 40 的糖尿病餐单，"
                    "请补充低 GI 主食/加餐菜谱或咨询注册营养师。"
                )
        plan_checks["meal_gl_guardrail_40"] = True
        plan_checks["high_gl_warning_count"] = sum(
            1 for meal in selected
            if any(flag.get("code") == "high_gl" for flag in meal.get("chronic_flags") or [])
        )
    # 对 API 消费者把“宏量达标”与“是否存在 GL 教育提醒”分开；overall_status 只汇总
    # 热量/宏量、partial/回退与未达标，不代表临床健康，也不因教育性 high_gl 警告而变成失败。
    plan_checks["macros_target_achieved"] = bool(plan_checks.get("target_achieved"))
    plan_checks["gl_education_warning_count"] = int(plan_checks.get("high_gl_warning_count", 0))
    if plan_checks.get("target_achieved") and not plan_checks.get("partial"):
        plan_checks["overall_status"] = (
            "fully_achieved_with_gl_warnings"
            if plan_checks["gl_education_warning_count"] > 0 else "fully_achieved"
        )

    total = {
        "calories_kcal": sum(int(item["calories_kcal"]) for item in selected),
        "protein_g": round(sum(float(item["protein_g"]) for item in selected), 1),
        "carbs_g": round(sum(float(item["carbs_g"] or 0) for item in selected), 1),
        "fat_g": round(sum(float(item["fat_g"] or 0) for item in selected), 1),
        "fiber_g": round(sum(float(item.get("fiber_g") or 0) for item in selected), 1),
        "added_sugar_g": round(sum(float(item.get("added_sugar_g") or 0) for item in selected), 1),
        "sodium_mg": round(sum(float(item.get("sodium_mg") or 0) for item in selected), 1),
        "purine_mg": round(sum(float(item.get("purine_mg") or 0) for item in selected), 1),
    }
    pantry_names = list(
        session.exec(select(PantryItem.name).where(PantryItem.user_id == user.id)).all()
    ) if user.id is not None else []
    shopping = _collect_shopping(selected, recipes_by_id, pantry_names)
    advice = _advice(user, goal, targets)
    if plan_day_type == "training":
        advice.insert(0, "今天是训练日：参考热量在基础目标上 +150 kcal、提高碳水占比，并安排了练后加餐；练前 1-2 小时别吃太油。")
    return {
        "scope": scope,
        "meal_type": meal_type,
        "goal": goal,
        "goal_label": goal_label,
        "day_type": plan_day_type,
        "day_type_label": {"training": "训练日", "rest": "休息日", "normal": "普通日"}.get(plan_day_type or "", None),
        "targets": {
            "daily_calories_kcal": context.daily_calorie_target,
            "protein_g": context.protein_target_g,
            "fat_g": context.fat_target_g,
            "carbs_g": context.carbs_target_g,
            "meal_kcal_min": context.meal_kcal_min,
            "meal_kcal_max": context.meal_kcal_max,
        },
        "meals": selected,
        "totals": total,
        "health_warnings": health_warnings,
        "plan_checks": plan_checks,
        "target_adjusted": chronic_fitness,
        "target_note": (
            "慢病与健身并存时采用维持期安全基线，不默认增肌/减脂盈余；请与医生或注册营养师确认个体化运动营养目标。"
            if chronic_fitness else ""
        ),
        "shopping_list": shopping,
        "activity_level": user.activity_level,
        "fitness_scene": getattr(user, "fitness_scene", None),
        "advice": advice,
        "disclaimer": "营养数字为估算，仅供参考；不构成医疗诊断、治疗方案或专业处方。",
    }


_WEEKLY_PLAN_CACHE: OrderedDict[tuple[Any, ...], tuple[float, dict[str, Any]]] = OrderedDict()
_WEEKLY_PLAN_CACHE_TTL = 120.0
_WEEKLY_PLAN_CACHE_MAX = 32
# 极短的本地快速命中层：命中后不必为构造完整缓存键而查询整张 Recipe/Favorite 表。
# 只缓存已算出的结果副本最多 2 秒（远小于 120 秒 TTL），是延迟优化，不替代完整键/Redis。
_WEEKLY_FAST_CACHE_TTL = 2.0
_WEEKLY_FAST_CACHE: OrderedDict[tuple[Any, ...], tuple[float, dict[str, Any]]] = OrderedDict()
_WEEKLY_PLAN_REDIS_PREFIX = "fridgechef:plan:week:"
_PLAN_CACHE_STATS: dict[str, int] = {"memory_hits": 0, "redis_hits": 0, "redis_writes": 0, "redis_errors": 0}
_MEAL_PLAN_REDIS_CLIENT: Any | None = None
_MEAL_PLAN_REDIS_URL: str | None = None
_MEAL_PLAN_REDIS_OVERRIDE: Any | None = None
_plan_cache_logger = logging.getLogger(__name__)


def configure_meal_plan_redis(client: Any | None) -> None:
    """测试/运维注入：None 恢复按 settings 懒建；显式 client 仅供故障注入测试。"""
    global _MEAL_PLAN_REDIS_OVERRIDE
    _MEAL_PLAN_REDIS_OVERRIDE = client


def _meal_plan_redis_client() -> Any | None:
    """仅设置 MEAL_PLAN_CACHE_BACKEND=redis 时启用；Redis 故障不得影响主流程。"""
    global _MEAL_PLAN_REDIS_CLIENT, _MEAL_PLAN_REDIS_URL
    if _MEAL_PLAN_REDIS_OVERRIDE is not None:
        return _MEAL_PLAN_REDIS_OVERRIDE
    if settings.meal_plan_cache_backend != "redis":
        return None
    url = settings.redis_url
    try:
        if _MEAL_PLAN_REDIS_CLIENT is None or _MEAL_PLAN_REDIS_URL != url:
            import redis

            common: dict[str, Any] = {
                "decode_responses": True,
                "socket_timeout": settings.redis_timeout_seconds,
                "socket_connect_timeout": settings.redis_timeout_seconds,
            }
            if settings.redis_cluster:
                from redis.cluster import RedisCluster

                _MEAL_PLAN_REDIS_CLIENT = RedisCluster.from_url(url, require_full_coverage=False, **common)
            else:
                _MEAL_PLAN_REDIS_CLIENT = redis.Redis.from_url(url, **common)
            _MEAL_PLAN_REDIS_URL = url
        return _MEAL_PLAN_REDIS_CLIENT
    except Exception as exc:  # noqa: BLE001
        _PLAN_CACHE_STATS["redis_errors"] += 1
        _plan_cache_logger.warning("meal plan redis unavailable: %s", type(exc).__name__)
        return None


def _weekly_redis_key(cache_key: tuple[Any, ...]) -> str:
    """跨进程稳定键：缓存元组本身只含用户快照/日期/菜谱快照，Redis 键只存其 SHA-256。"""
    canonical = json.dumps(cache_key, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return _WEEKLY_PLAN_REDIS_PREFIX + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _redis_get_weekly_plan(cache_key: tuple[Any, ...]) -> dict[str, Any] | None:
    client = _meal_plan_redis_client()
    if client is None:
        return None
    try:
        raw = client.get(_weekly_redis_key(cache_key))
        if raw is None:
            return None
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("cached weekly plan is not an object")
        _PLAN_CACHE_STATS["redis_hits"] += 1
        return value
    except Exception as exc:  # noqa: BLE001
        _PLAN_CACHE_STATS["redis_errors"] += 1
        _plan_cache_logger.warning("meal plan redis get failed: %s", type(exc).__name__)
        return None


def _redis_set_weekly_plan(cache_key: tuple[Any, ...], plan: dict[str, Any]) -> None:
    client = _meal_plan_redis_client()
    if client is None:
        return
    try:
        payload = json.dumps(plan, ensure_ascii=False, separators=(",", ":"))
        client.set(_weekly_redis_key(cache_key), payload, ex=max(1, int(_WEEKLY_PLAN_CACHE_TTL)))
        _PLAN_CACHE_STATS["redis_writes"] += 1
    except Exception as exc:  # noqa: BLE001
        _PLAN_CACHE_STATS["redis_errors"] += 1
        _plan_cache_logger.warning("meal plan redis set failed: %s", type(exc).__name__)


def _store_memory_weekly_plan(cache_key: tuple[Any, ...], plan: dict[str, Any]) -> None:
    _WEEKLY_PLAN_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(plan))
    _WEEKLY_PLAN_CACHE.move_to_end(cache_key)
    while len(_WEEKLY_PLAN_CACHE) > _WEEKLY_PLAN_CACHE_MAX:
        _WEEKLY_PLAN_CACHE.popitem(last=False)


def clear_meal_plan_cache() -> None:
    """测试/运维显式清空周计划进程内缓存（如启用 Redis，同时清本应用前缀）。"""
    _WEEKLY_PLAN_CACHE.clear()
    _WEEKLY_FAST_CACHE.clear()
    for key in _PLAN_CACHE_STATS:
        _PLAN_CACHE_STATS[key] = 0
    client = _meal_plan_redis_client()
    if client is not None:
        try:
            keys = list(client.scan_iter(match=_WEEKLY_PLAN_REDIS_PREFIX + "*", count=200))
            if keys:
                client.delete(*keys)
        except Exception as exc:  # noqa: BLE001
            _PLAN_CACHE_STATS["redis_errors"] += 1
            _plan_cache_logger.warning("meal plan redis clear failed: %s", type(exc).__name__)


def _weekly_cache_key(
    session: Session,
    user: User,
    day_type: str | None,
    start_date: date | None = None,
) -> tuple[Any, ...]:
    """键含用户全部规划字段、当日日期、菜谱/收藏快照；TTL 120s 内返回副本避免串数据。"""
    snapshot = _weekly_user_snapshot(user)
    recipe_rows = session.exec(select(Recipe).order_by(col(Recipe.id))).all()
    recipe_snapshot = [
        [row.id, row.title, row.calories_kcal, row.protein_g, row.carbs_g, row.fat_g] for row in recipe_rows
    ]
    recipes_sig = hashlib.sha256(
        json.dumps(recipe_snapshot, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()
    if user.id is not None:
        favorites = session.exec(select(Favorite).order_by(col(Favorite.id))).all()
        favorite_ids = tuple(int(item.recipe_id) for item in favorites)
    else:
        favorite_ids = ()
    effective_start = (start_date or date.today()).isoformat()
    return (
        snapshot,
        day_type,
        date.today().isoformat(),
        effective_start,
        recipes_sig,
        favorite_ids,
    )


def _weekly_user_snapshot(user: User) -> tuple[tuple[str, str], ...]:
    return tuple(sorted(
        (key, repr(value)) for key, value in user.model_dump(
            exclude={"username", "password_hash", "created_at", "updated_at"}
        ).items()
    ))


def _remember_fast_weekly_plan(fast_key: tuple[Any, ...], plan: dict[str, Any]) -> None:
    _WEEKLY_FAST_CACHE[fast_key] = (time.monotonic(), copy.deepcopy(plan))
    _WEEKLY_FAST_CACHE.move_to_end(fast_key)
    while len(_WEEKLY_FAST_CACHE) > _WEEKLY_PLAN_CACHE_MAX:
        _WEEKLY_FAST_CACHE.popitem(last=False)


_WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def resolve_plan_start(value: str | None) -> date:
    """把餐单的 start 参数解析成周计划起始日。"""
    keyword = (value or "today").strip().lower()
    today = date.today()
    if keyword == "today":
        return today
    if keyword == "tomorrow":
        return today + timedelta(days=1)
    if keyword == "this_week":
        return today - timedelta(days=today.weekday())
    if keyword == "next_week":
        return today - timedelta(days=today.weekday()) + timedelta(days=7)
    try:
        return date.fromisoformat(keyword)
    except ValueError as exc:
        raise FitnessPlanError(
            "start 只能是 today / tomorrow / this_week / next_week 或 YYYY-MM-DD"
        ) from exc


def build_weekly_meal_plan(
    session: Session,
    user: User,
    *,
    day_type: str | None = None,
    start_date: date | None = None,
) -> dict[str, Any]:
    """周度食谱：7 天，每天调用一次单日餐单；默认按每周训练频次安排训练日 / 休息日。

    start_date 缺省为今天；用户说「下周」时由调用方传入下周一，避免餐单日期错位。
    """
    targets = targets_for_user(user)
    if targets is None:
        raise FitnessPlanError("先完善身体档案里的性别、年龄、身高、体重和活动量，再生成周度食谱")
    start = start_date or date.today()
    fast_key = (
        _weekly_user_snapshot(user),
        day_type,
        date.today().isoformat(),
        start.isoformat(),
    )
    fast = _WEEKLY_FAST_CACHE.get(fast_key)
    if fast is not None and time.monotonic() - fast[0] < _WEEKLY_FAST_CACHE_TTL:
        _PLAN_CACHE_STATS["memory_hits"] += 1
        return copy.deepcopy(fast[1])
    cache_key = _weekly_cache_key(session, user, day_type, start)
    cached = _WEEKLY_PLAN_CACHE.get(cache_key)
    if cached is not None and time.monotonic() - cached[0] < _WEEKLY_PLAN_CACHE_TTL:
        _PLAN_CACHE_STATS["memory_hits"] += 1
        _WEEKLY_PLAN_CACHE.move_to_end(cache_key)
        _remember_fast_weekly_plan(fast_key, cached[1])
        return copy.deepcopy(cached[1])
    shared = _redis_get_weekly_plan(cache_key)
    if shared is not None:
        _store_memory_weekly_plan(cache_key, shared)
        _remember_fast_weekly_plan(fast_key, shared)
        return copy.deepcopy(shared)
    training_count = user.training_days_per_week
    if training_count is None:
        training_count = 3 if profile_direction(user) == "fitness" else 0
    training_count = max(0, min(7, int(training_count)))
    training_indices = {
        round(i * 7 / training_count + 0.5) % 7 for i in range(training_count)
    } if training_count else set()
    kinds: list[str] = []
    for offset in range(7):
        if profile_direction(user) != "fitness":
            kind = "normal"
        elif day_type:
            kind = day_type
        else:
            kind = "training" if offset in training_indices else "rest"
        kinds.append(kind)

    # 每个 day_type 需要多少天；按各自 variant 序列挑出“达标且互不相同”的候选池。
    # 新增食谱会改变贪心排序，原本 variant=第几天 可能落到 partial 或重复；这里在固定上限内
    # 向后扫描 variant，仍只接受同一套达标阈值与安全上限，不放松判定。
    needed: dict[str, int] = {}
    for kind in kinds:
        needed[kind] = needed.get(kind, 0) + 1
    pools: dict[str, list[dict[str, Any]]] = {}
    fallback_plan: dict[str, dict[str, Any]] = {}
    seen_signatures: set[tuple[int, ...]] = set()
    scan_deadline = time.monotonic() + _WEEKLY_SCAN_BUDGET_SECONDS
    options_cache: dict[tuple[str, float], list[dict[str, Any]]] = {}
    for kind, need in needed.items():
        pool: list[dict[str, Any]] = []
        variant_cursor = 0
        consecutive_misses = 0
        while len(pool) < need and variant_cursor < _WEEKLY_SCAN_MAX_VARIANTS:
            # 每种日型至少尝试一次（拿 fallback），其余扫描受总预算约束。
            if variant_cursor > 0 and time.monotonic() >= scan_deadline:
                break
            try:
                candidate = build_fitness_meal_plan(
                    session, user, scope="day", day_type=kind, variant=variant_cursor,
                    _options_cache=options_cache,
                )
            except FitnessPlanError:
                variant_cursor += 1
                consecutive_misses += 1
                if consecutive_misses >= _WEEKLY_SCAN_MAX_MISSES:
                    break
                continue
            variant_cursor += 1
            if kind not in fallback_plan:
                fallback_plan[kind] = candidate
            checks = candidate.get("plan_checks", {})
            if not checks.get("target_achieved") or checks.get("partial"):
                consecutive_misses += 1
                if consecutive_misses >= _WEEKLY_SCAN_MAX_MISSES:
                    break
                continue
            signature = tuple(int(meal.get("recipe_id") or 0) for meal in candidate.get("meals", []))
            if signature in seen_signatures:
                consecutive_misses += 1
                if consecutive_misses >= _WEEKLY_SCAN_MAX_MISSES:
                    break
                continue
            consecutive_misses = 0
            seen_signatures.add(signature)
            pool.append(candidate)
        pools[kind] = pool

    days: list[dict[str, Any]] = []
    assigned: dict[str, int] = {}
    for offset, kind in enumerate(kinds):
        pool = pools[kind]
        index = assigned.get(kind, 0)
        assigned[kind] = index + 1
        if index < len(pool):
            plan = pool[index]
        elif pool:
            plan = copy.deepcopy(pool[index % len(pool)])
        elif kind in fallback_plan:
            plan = copy.deepcopy(fallback_plan[kind])
        else:
            # 该 kind 在扫描上限内连可返回的餐单都没有：沿用原行为把错误抛给调用方。
            plan = build_fitness_meal_plan(
                session, user, scope="day", day_type=kind, variant=index,
                _options_cache=options_cache,
            )
        day_date = start + timedelta(days=offset)
        days.append({
            "date": day_date.isoformat(),
            "weekday": day_date.weekday(),
            "weekday_label": _WEEKDAY_LABELS[day_date.weekday()],
            "day_type": kind,
            "day_type_label": plan.get("day_type_label") or {"training": "训练日", "rest": "休息日", "normal": "普通日"}.get(kind, kind),
            "meals": plan["meals"],
            "totals": plan["totals"],
            "targets": plan["targets"],
            "plan_checks": plan.get("plan_checks", {}),
            "health_warnings": plan.get("health_warnings", []),
        })
    avg = {
        key: round(sum(float(day["totals"].get(key) or 0) for day in days) / 7, 1)
        for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g")
    }
    variety_limited = len({
        tuple(meal.get("recipe_id") for meal in day.get("meals", [])) for day in days
    }) < 7
    all_days_fully_achieved = len(days) == 7 and all(
        bool(day.get("plan_checks", {}).get("target_achieved"))
        and not bool(day.get("plan_checks", {}).get("partial"))
        for day in days
    )
    result = {
        "scope": "week",
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=6)).isoformat(),
        "training_days_per_week": training_count,
        "days": days,
        "average_totals": avg,
        "targets": days[0]["targets"] if days else {},
        "all_days_fully_achieved": all_days_fully_achieved,
        "overall_status": "fully_achieved" if all_days_fully_achieved else "partial",
        "gl_education_warning_count": sum(
            int(day.get("plan_checks", {}).get("gl_education_warning_count") or 0)
            for day in days
        ),
        "variety_limited": variety_limited,
        "variety_note": (
            "当前目标与慢病/过敏限制下可行菜单较少，部分日期重复了基础餐单；建议手动替换或咨询注册营养师。"
            if variety_limited else ""
        ),
        "note": "周度食谱是 7 天参考搭配，不是必须照吃的处方；同一天可替换为收藏或手头食材。",
        "disclaimer": "营养数字为估算，仅供参考；不构成医疗诊断、治疗方案或专业处方。",
    }
    _store_memory_weekly_plan(cache_key, result)
    _remember_fast_weekly_plan(fast_key, result)
    _redis_set_weekly_plan(cache_key, result)
    return result


def _weekly_plan_cache_info() -> dict[str, Any]:
    """缓存观测：条数/TTL/后端与命中计数。不暴露任何用户内容。"""
    return {
        "entries": len(_WEEKLY_PLAN_CACHE),
        "ttl_seconds": _WEEKLY_PLAN_CACHE_TTL,
        "max_entries": _WEEKLY_PLAN_CACHE_MAX,
        "backend": "redis" if _meal_plan_redis_client() is not None else "memory",
        "stats": dict(_PLAN_CACHE_STATS),
    }


def _mark_training_day_fallback(plan: dict[str, Any]) -> dict[str, Any]:
    """把休息日安全基线标成训练日回退的 partial 方案（保留原达标宏量含义，仅作参考）。"""
    plan["plan_checks"]["partial"] = True
    plan["plan_checks"]["overall_status"] = "training_day_fallback"
    plan["plan_checks"]["training_day_fallback"] = True
    plan["requested_day_type"] = "training"
    plan.setdefault("health_warnings", []).append({
        "code": "training_day_fallback",
        "level": "warning",
        "tag": "general",
        "title": "训练日目标无法在安全上限内达到",
        "message": "已改提供休息日安全基线参考，未按训练日加餐/加碳水目标达标；请咨询注册营养师调整目标。",
    })
    return plan


def build_fitness_meal_plan(
    session: Session,
    user: User,
    *,
    scope: str = "day",
    meal_type: str | None = None,
    day_type: str | None = None,
    variant: int = 0,
    _options_cache: dict[tuple[str, float], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """公开入口：慢病训练日若安全上限不可达，回退到同目标休息日安全基线并明确标记 partial。"""
    if scope == "day" and variant == 0 and user.chronic_tags:
        # 慢病默认入口的确定性快速通道：先尝试 variant=1（一轮逐槽替换、无随机重启）。
        # 它在本轮 32 个慢病日组合中 31 个可直接达标，训练日/休息日/普通日都适用；
        # 只有高血压健身训练日这一例失败，此时直接用 variant=1 的休息日基线做回退，
        # 不必先跑完默认 variant 的整段替换搜索再重复一遍休息日搜索。
        try:
            fast = _build_fitness_meal_plan_core(
                session, user, scope=scope, meal_type=meal_type, day_type=day_type, variant=1,
                _options_cache=_options_cache,
            )
        except FitnessPlanError:
            fast = None
        if fast is not None:
            checks = fast.get("plan_checks", {})
            if checks.get("target_achieved") and not checks.get("partial"):
                return fast
        if day_type == "training":
            try:
                rest_fast = _build_fitness_meal_plan_core(
                    session, user, scope=scope, meal_type=meal_type, day_type="rest", variant=1,
                    _options_cache=_options_cache,
                )
            except FitnessPlanError:
                rest_fast = None
            if rest_fast is not None:
                checks = rest_fast.get("plan_checks", {})
                if checks.get("target_achieved") and not checks.get("partial"):
                    return _mark_training_day_fallback(rest_fast)
    try:
        return _build_fitness_meal_plan_core(
            session, user, scope=scope, meal_type=meal_type, day_type=day_type, variant=variant,
            _options_cache=_options_cache,
        )
    except FitnessPlanError as exc:
        if scope != "day" or day_type != "training" or not user.chronic_tags or "慢病日上限" not in str(exc):
            raise
        plan = _build_fitness_meal_plan_core(
            session, user, scope=scope, meal_type=meal_type, day_type="rest", variant=variant,
            _options_cache=_options_cache,
        )
        return _mark_training_day_fallback(plan)


def save_shopping_items(session: Session, user: User, plan: dict[str, Any]) -> list[dict[str, Any]]:
    """把餐单采购清单中还没有写进购物清单的项保存，跳过已在冰箱里的食材。"""
    from app.models import ShoppingItem

    existing = {
        (item.name.strip().lower(), item.unit or "")
        for item in session.exec(select(ShoppingItem).where(ShoppingItem.user_id == user.id)).all()
    }
    added: list[ShoppingItem] = []
    for item in plan["shopping_list"]["items"]:
        if item["in_pantry"]:
            continue
        name = str(item["name"]).strip()
        unit = str(item.get("unit") or "")
        key = (name.lower(), unit)
        if not name or key in existing:
            continue
        record = ShoppingItem(
            user_id=user.id or 0,
            name=name,
            quantity=str(item.get("amount") or ""),
            unit=unit or None,
        )
        session.add(record)
        added.append(record)
        existing.add(key)
    session.commit()
    for record in added:
        session.refresh(record)
    return [
        {"id": record.id, "name": record.name, "quantity": record.quantity, "unit": record.unit, "done": record.done}
        for record in added
    ]


def list_shopping_items(session: Session, user: User) -> list[dict[str, Any]]:
    from app.models import ShoppingItem

    rows = session.exec(
        select(ShoppingItem)
        .where(ShoppingItem.user_id == user.id)
        .order_by(ShoppingItem.id)  # type: ignore[arg-type]
    ).all()
    return [
        {"id": row.id, "name": row.name, "quantity": row.quantity, "unit": row.unit, "done": row.done}
        for row in rows
    ]
