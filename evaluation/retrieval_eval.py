"""本地菜谱问答检索固定金标（T-191）。

用测试夹具 recipes.json 的菜谱标题 × 四种自然问法检查 answer_recipe_question
的 top1 是否返回该菜；未知菜查询不得硬凑答案。只覆盖检索回归，
不代表 LLM 自由回答质量、真实语音识别率或医疗/营养准确性。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.models import Recipe  # noqa: E402
from app.services.recipe_rag import answer_recipe_question  # noqa: E402

CASES_PATH = ROOT / "evaluation" / "retrieval_cases.json"
RESULTS_PATH = ROOT / "evaluation" / "results" / "retrieval.json"


def _load_recipes() -> list[Recipe]:
    raw = json.loads((ROOT / "test_support" / "fixtures" / "recipes.json").read_text(encoding="utf-8"))
    return [Recipe.model_validate({**item, "id": index}) for index, item in enumerate(raw, 1)]


def evaluate_retrieval() -> dict[str, Any]:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    recipes = _load_recipes()
    variants = list(cases["variants"])
    positives: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for recipe in recipes:
        for suffix in variants:
            query = recipe.title + suffix
            reply = answer_recipe_question(query, recipes, top_k=3)
            sources = reply.get("sources") or []
            top_title = str(sources[0].get("title") or "") if sources else ""
            passed = bool(reply.get("matched")) and top_title == recipe.title
            row = {"query": query, "expected": recipe.title, "top1": top_title, "passed": passed}
            positives.append(row)
            if not passed:
                failures.append(row)
    negatives = []
    for query in cases["negative_queries"]:
        reply = answer_recipe_question(query, recipes, top_k=3)
        passed = not reply.get("matched") and not (reply.get("sources") or [])
        row = {"query": query, "matched": bool(reply.get("matched")), "passed": passed}
        negatives.append(row)
        if not passed:
            failures.append({**row, "expected": "空结果"})
    hits = sum(1 for row in positives if row["passed"])
    rejected = sum(1 for row in negatives if row["passed"])
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "scope": [
            "本地菜谱检索：52 道内置菜 × 4 种问法，top1 必须命中菜名",
            "20 条未知菜/虚构菜查询必须 matched=false 且 sources=[]",
            "不覆盖真实语音识别、LLM 生成质量、视觉识别、营养准确性",
        ],
        "variants": variants,
        "positive_total": len(positives),
        "top1_hits": hits,
        "top1_accuracy": round(hits / len(positives), 4) if positives else 0,
        "negative_total": len(negatives),
        "negatives_rejected": rejected,
        "passed": hits == len(positives) and rejected == len(negatives),
        "failures": failures,
        "negative_cases": negatives,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="运行本地菜谱问答检索金标")
    parser.add_argument("--write", action="store_true", help="写入 evaluation/results/retrieval.json")
    args = parser.parse_args()
    result = evaluate_retrieval()
    print(
        f"检索 top1：{result['top1_hits']}/{result['positive_total']}；"
        f"未知菜拒答：{result['negatives_rejected']}/{result['negative_total']}"
    )
    if args.write:
        RESULTS_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"已写入 {RESULTS_PATH.relative_to(ROOT)}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
