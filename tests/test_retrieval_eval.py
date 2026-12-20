"""T-191：本地菜谱问答检索金标与提交结果回归。"""

from __future__ import annotations

import json
from pathlib import Path

from evaluation.retrieval_eval import RESULTS_PATH, evaluate_retrieval

ROOT = Path(__file__).resolve().parents[1]


def test_committed_retrieval_result_matches_current_run() -> None:
    committed = json.loads((ROOT / "evaluation" / "results" / "retrieval.json").read_text(encoding="utf-8"))
    fresh = evaluate_retrieval()
    assert {k: v for k, v in committed.items() if k != "generated_at"} == {
        k: v for k, v in fresh.items() if k != "generated_at"
    }
    assert fresh["positive_total"] == 196 and fresh["top1_hits"] == 196
    assert fresh["negative_total"] == 20 and fresh["negatives_rejected"] == 20
    assert fresh["passed"] is True and fresh["failures"] == []


def test_retrieval_result_path_is_committed() -> None:
    assert RESULTS_PATH.exists() and RESULTS_PATH.name == "retrieval.json"
