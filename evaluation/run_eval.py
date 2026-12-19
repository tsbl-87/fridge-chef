"""固定评测：推荐引擎金标用例 + 菜谱营养标注内部一致性检查。

运行：.venv\\Scripts\\python.exe evaluation\\run_eval.py --write
结论只覆盖“规则引擎在固定输入下是否按产品约束工作”，不是真实用户留存证明，
也不是营养学绝对准确性的外部认证。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# 纯本地固定评测不需要登录；给 Settings 一个只在本脚本内有效的占位密钥。
os.environ.setdefault("JWT_SECRET", "evaluation-only-not-for-production-0123456789")

from app.models import Recipe, User  # noqa: E402
from app.services.nutrition_context import build_nutrition_context  # noqa: E402
from app.services.prompt_registry import prompt_metadata  # noqa: E402
from app.services.recipe_engine import recommend_recipes  # noqa: E402

CASES_PATH = ROOT / "evaluation" / "recommendation_cases.json"
RESULTS_PATH = ROOT / "evaluation" / "results" / "latest.json"
RECIPES_PATH = ROOT / "data" / "recipes.json"
NUTRITION_TOLERANCE_PCT = 15.0


def load_recipes() -> list[Recipe]:
    raw = json.loads(RECIPES_PATH.read_text(encoding="utf-8"))
    return [
        Recipe.model_validate({**item, "id": index})
        for index, item in enumerate(raw, start=1)
    ]


def load_cases() -> list[dict[str, Any]]:
    document = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    return list(document["cases"])


def _searchable(recipe: Recipe) -> str:
    ingredient_names = [
        str(item.get("name", ""))
        for item in (recipe.ingredients or [])
        if isinstance(item, dict)
    ]
    return " ".join([recipe.title, *ingredient_names]).lower()


def _eval_user(input_data: dict[str, Any]) -> User:
    goal = input_data.get("goal")
    fitness = bool(goal and goal != "maintain")
    return User(
        username="golden-eval",
        password_hash="not-used-by-eval",
        goal=goal or "maintain",
        profile_direction="fitness" if fitness else "healthy",
        fitness_goals=[goal] if fitness else [],
        allergens=list(input_data.get("allergens") or []),
        dietary_restrictions=list(input_data.get("dietary_restrictions") or []),
    )


def _check_case(
    case: dict[str, Any],
    recipes: list[Recipe],
) -> tuple[dict[str, Any], list[str]]:
    input_data = case["input"]
    checks = case.get("checks") or {}
    user = _eval_user(input_data)
    context = build_nutrition_context(user, goal_override=input_data.get("goal"))
    recipes_by_title = {recipe.title: recipe for recipe in recipes}
    favorite_title = input_data.get("favorite_title")
    favorite_ids = (
        [recipes_by_title[favorite_title].id]
        if favorite_title and favorite_title in recipes_by_title
        else []
    )

    rows = recommend_recipes(
        recipes,
        input_data.get("pantry") or [],
        limit=3,
        max_time_minutes=input_data.get("max_time_minutes"),
        goal=input_data.get("goal"),
        extra_ingredients=input_data.get("extra_ingredients") or [],
        taste_prefs=input_data.get("taste_prefs") or None,
        craving=bool(input_data.get("craving")),
        remaining_kcal=input_data.get("remaining_kcal"),
        exclude_allergens=user.allergens or [],
        exclude_ingredient_terms=context.avoid_terms,
        favorite_recipe_ids=favorite_ids,
        diversify=True,
    )
    titles = [row["recipe"].title for row in rows]
    failures: list[str] = []

    if checks.get("must_be_empty"):
        if titles:
            failures.append("应返回空列表")
        return {
            "id": case["id"],
            "passed": not failures,
            "titles": titles,
            "failures": failures,
        }, []

    expected_count = int(checks.get("top3_count", 3))
    if len(rows) != expected_count:
        failures.append(f"返回数量 {len(rows)}，应为 {expected_count}")
    if checks.get("top1") and (not titles or titles[0] != checks["top1"]):
        failures.append(f"top1 应为 {checks['top1']}，实际 {titles[:1]}")
    for wanted in checks.get("top3_contains") or []:
        if wanted not in titles:
            failures.append(f"top3 缺少 {wanted}")

    banned_terms = [term for term in context.avoid_terms if term]
    safety_hits: list[str] = []
    for row in rows:
        recipe = row["recipe"]
        text = _searchable(recipe)
        hit = next((term for term in banned_terms if term.lower() in text), None)
        if hit:
            safety_hits.append(f"{recipe.title} 命中禁用词“{hit}”")
    failures.extend(safety_hits)

    all_calories_lte = checks.get("all_calories_lte")
    if all_calories_lte is not None and any(
        (row["recipe"].calories_kcal or 0) > all_calories_lte for row in rows
    ):
        failures.append(f"有推荐超过 {all_calories_lte} kcal")
    all_time_lte = checks.get("all_time_lte")
    if all_time_lte is not None and any(
        (row["recipe"].time_minutes or 0) > all_time_lte for row in rows
    ):
        failures.append(f"有推荐超过 {all_time_lte} 分钟")
    all_protein_gte = checks.get("all_protein_gte")
    if all_protein_gte is not None and any(
        (row["recipe"].protein_g or 0) < all_protein_gte for row in rows
    ):
        failures.append(f"有推荐蛋白质低于 {all_protein_gte} g")
    wanted_flavors = set(checks.get("top3_all_flavor_any") or [])
    if wanted_flavors and any(
        not (wanted_flavors & set(row["recipe"].flavor_tags or [])) for row in rows
    ):
        failures.append(f"前三条不都带口味标签 {sorted(wanted_flavors)}")

    return {
        "id": case["id"],
        "passed": not failures,
        "titles": titles,
        "failures": failures,
    }, safety_hits


def evaluate_recommendations(recipes: list[Recipe]) -> dict[str, Any]:
    cases = load_cases()
    results: list[dict[str, Any]] = []
    safety_hits: list[str] = []
    goals: set[str] = set()
    for case in cases:
        result, hits = _check_case(case, recipes)
        results.append(result)
        safety_hits.extend(f"{case['id']}: {hit}" for hit in hits)
        goal = case["input"].get("goal")
        if goal:
            goals.add(goal)

    passed = sum(1 for result in results if result["passed"])
    top1_cases = [case for case in cases if case.get("checks", {}).get("top1")]
    top1_hits = sum(
        1
        for case, result in zip(cases, results, strict=True)
        if case.get("checks", {}).get("top1")
        and result["titles"][:1] == [case["checks"]["top1"]]
    )
    return {
        "total": len(results),
        "passed": passed,
        "pass_rate": round(passed / len(results), 4) if results else 0.0,
        "top1_expectations": len(top1_cases),
        "top1_hits": top1_hits,
        "top1_accuracy": round(top1_hits / len(top1_cases), 4) if top1_cases else 0.0,
        "safety_violations": len(safety_hits),
        "safety_hits": safety_hits,
        "goal_coverage": sorted(goals),
        "cases": results,
    }


def evaluate_nutrition(recipes: list[Recipe]) -> dict[str, Any]:
    deviations: list[float] = []
    problems: list[str] = []
    titles = [recipe.title for recipe in recipes]
    if len(titles) != len(set(titles)):
        problems.append("菜谱标题有重复")
    for recipe in recipes:
        label = recipe.title
        if not recipe.ingredients or not recipe.steps or not recipe.title:
            problems.append(f"{label}: 标题、用料或步骤不完整")
        if not recipe.calories_kcal or recipe.calories_kcal <= 0:
            problems.append(f"{label}: 热量缺失或非正数")
            continue
        protein = recipe.protein_g or 0
        carbs = recipe.carbs_g or 0
        fat = recipe.fat_g or 0
        atwater = 4 * protein + 4 * carbs + 9 * fat
        deviation = abs(atwater - recipe.calories_kcal) / recipe.calories_kcal * 100
        deviations.append(deviation)
        if deviation > NUTRITION_TOLERANCE_PCT:
            problems.append(
                f"{label}: 标注 {recipe.calories_kcal} kcal，宏量折算 {atwater:.0f} kcal，"
                f"偏差 {deviation:.1f}%"
            )
    return {
        "recipe_count": len(recipes),
        "checked": len(deviations),
        "passed": not problems,
        "macro_energy_consistent": sum(
            1 for value in deviations if value <= NUTRITION_TOLERANCE_PCT
        ),
        "tolerance_pct": NUTRITION_TOLERANCE_PCT,
        "max_deviation_pct": round(max(deviations), 2) if deviations else None,
        "avg_deviation_pct": round(sum(deviations) / len(deviations), 2)
        if deviations
        else None,
        "problems": problems,
    }


def evaluate_all() -> dict[str, Any]:
    recipes = load_recipes()
    recommendation = evaluate_recommendations(recipes)
    nutrition = evaluate_nutrition(recipes)
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "prompt": prompt_metadata(),
        "recommendation": recommendation,
        "nutrition": nutrition,
        "scope": [
            "推荐引擎固定金标：目标、口味、过敏/忌口、解馋预算、时间、收藏、冰箱外食材",
            "营养标注内部一致性：标注热量与 4/4/9 宏量折算对照（容差 ±15%）",
            "不等同于真实用户留存/满意度；不等同于食物成分数据库级别的绝对营养准确性",
        ],
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="运行 FridgeChef 固定评测")
    parser.add_argument("--write", action="store_true", help="把结果写到 evaluation/results/latest.json")
    args = parser.parse_args()
    result = evaluate_all()
    recommendation = result["recommendation"]
    nutrition = result["nutrition"]
    print(
        f"推荐金标：{recommendation['passed']}/{recommendation['total']} 通过；"
        f"top1 {recommendation['top1_hits']}/{recommendation['top1_expectations']}；"
        f"安全词命中 {recommendation['safety_violations']} 条"
    )
    print(
        f"营养核验：{nutrition['macro_energy_consistent']}/{nutrition['checked']} 条符合 ±"
        f"{nutrition['tolerance_pct']:g}% 容差；最大偏差 {nutrition['max_deviation_pct']}%"
    )
    for row in recommendation["cases"]:
        if not row["passed"]:
            print(f"FAIL {row['id']}: {'；'.join(row['failures'])}")
    if args.write:
        RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        RESULTS_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"已写入 {RESULTS_PATH.relative_to(ROOT)}")
    return 0 if recommendation["passed"] == recommendation["total"] and nutrition["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
