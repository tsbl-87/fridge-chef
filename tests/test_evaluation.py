"""固定评测：推荐金标与营养标注内部一致性必须保持通过。"""

import json
from pathlib import Path

from evaluation.run_eval import evaluate_all


def test_fixed_recommendation_and_nutrition_evaluation_passes() -> None:
    result = evaluate_all()
    recommendation = result["recommendation"]
    protein_priority = result["protein_priority"]
    nutrition = result["nutrition"]

    assert recommendation["total"] == 18
    assert recommendation["passed"] == recommendation["total"]
    assert recommendation["safety_violations"] == 0
    assert recommendation["top1_hits"] == recommendation["top1_expectations"] == 16
    assert protein_priority["total"] == 6
    assert protein_priority["passed"] == protein_priority["total"]
    assert protein_priority["safety_violations"] == 0
    assert recommendation["goal_coverage"] == [
        "body_recomp",
        "gain_muscle",
        "gain_weight",
        "lose_fat",
        "lose_weight",
        "maintain",
    ]
    assert nutrition["checked"] == 52
    assert nutrition["macro_energy_consistent"] == 52
    assert nutrition["passed"] is True
    assert nutrition["max_deviation_pct"] <= nutrition["tolerance_pct"]


def test_committed_evaluation_result_matches_current_run() -> None:
    root = Path(__file__).resolve().parents[1]
    committed = json.loads(
        (root / "evaluation" / "results" / "latest.json").read_text(encoding="utf-8")
    )
    fresh = evaluate_all()
    assert committed["recommendation"] == fresh["recommendation"]
    assert committed["protein_priority"] == fresh["protein_priority"]
    assert committed["nutrition"] == fresh["nutrition"]
    assert committed["scope"] == fresh["scope"]
    # T-149：prompt 一变（hash 变）就必须重跑评测并 --write，否则这里会失败。
    assert committed["prompt"] == fresh["prompt"]
    assert fresh["prompt"]["id"] == "system.v6"
