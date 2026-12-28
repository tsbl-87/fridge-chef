"""营养证据台账审计：区分权威宏量匹配与仍待外部审校的本地估计字段。

只读测试夹具 food_nutrition.json 与 food_sources.json，输出机器可读审计摘要；
不会生成或冒充注册营养师/临床评审结论。
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def build_audit() -> dict[str, Any]:
    foods = json.loads((ROOT / "test_support" / "fixtures" / "food_nutrition.json").read_text(encoding="utf-8"))
    sources = json.loads((ROOT / "test_support" / "fixtures" / "food_sources.json").read_text(encoding="utf-8"))
    registry = sources.get("foods") or {}
    rows = []
    status_counts: Counter[str] = Counter()
    for food in foods:
        name = food["food_name"]
        src = registry.get(name) or {}
        status = src.get("status") or "local_estimate"
        status_counts[status] += 1
        rows.append({
            "food_name": name,
            "macro_evidence_status": status,
            "has_fdc_id": src.get("fdc_id") is not None,
            "gi_source_present": bool(src.get("gi_source")),
            "gi_source_declares_local": "本地估算" in str(src.get("gi_source") or ""),
            "purine_source_present": bool(src.get("purine_source")),
            "added_sugar_source_present": bool(src.get("added_sugar_source")),
            "gi_value": food.get("gi_value"),
            "purine_mg": food.get("purine_mg"),
            "added_sugar_g": food.get("added_sugar_g"),
        })
    missing_purine = [row["food_name"] for row in rows if not row["purine_source_present"]]
    missing_sugar = [row["food_name"] for row in rows if not row["added_sugar_source_present"]]
    gi_local = [row["food_name"] for row in rows if row["gi_source_declares_local"]]
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "scope": "test_support/fixtures food_nutrition.json 71 rows vs food_sources.json; documentation/provenance audit only",
        "total_foods": len(foods),
        "macro_evidence_status_counts": dict(status_counts),
        "fields": {
            "gi_value": {
                "evidence_level": "local_estimate",
                "with_gi_source_text": sum(1 for row in rows if row["gi_source_present"]),
                "declared_local_in_source": len(gi_local),
                "externally_reviewed": False,
                "gap": "GI values are course/demo local estimates; not matched item-by-item to a citable GI table or dietitian-reviewed.",
            },
            "purine_mg_and_level": {
                "evidence_level": "local_estimate",
                "with_dedicated_source_field": len(rows) - len(missing_purine),
                "missing_dedicated_source": len(missing_purine),
                "externally_reviewed": False,
                "gap": "Purine values have no per-item source field in food_sources.json and need a documented reference/review.",
            },
            "added_sugar_g": {
                "evidence_level": "local_estimate",
                "with_dedicated_source_field": len(rows) - len(missing_sugar),
                "missing_dedicated_source": len(missing_sugar),
                "externally_reviewed": False,
                "gap": "Added sugar values have no per-item source field in food_sources.json and need product/recipe-level evidence or reviewer sign-off.",
            },
        },
        "external_review": {
            "registered_dietitian_blind_review": "not_completed",
            "clinician_review": "not_completed",
            "special_population_validation": "not_completed",
            "review_packet": "docs/33-营养临床评审包.md",
        },
        "limitation": "This audit records missing provenance; it does not turn local estimates into clinical evidence.",
        "rows": rows,
    }


def main() -> int:
    out = ROOT / "evaluation" / "results" / "nutrition-evidence-audit.json"
    out.write_text(json.dumps(build_audit(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
