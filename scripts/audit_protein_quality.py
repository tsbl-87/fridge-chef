"""核对 data/protein_quality.json 的证据标记与本地食物营养库是否一致。

- evidence_level=usda_fdc 的条目：在本项目 food_nutrition.json 中必须有同名条目、
  protein_g 与表中每 100g 值一致，且 food_sources.json 中同 FDC 编号。
- 其他条目只标记为 local_estimate，不声称权威核验。
本脚本只读数据文件；输出可写到 --out 供证据留档。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUALITY = ROOT / "data" / "protein_quality.json"
NUTRITION = ROOT / "data" / "food_nutrition.json"
SOURCES = ROOT / "data" / "food_sources.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    pq = json.loads(QUALITY.read_text(encoding="utf-8"))
    local = {row["food_name"]: row for row in json.loads(NUTRITION.read_text(encoding="utf-8"))}
    sources = json.loads(SOURCES.read_text(encoding="utf-8")).get("foods", {})
    rows = []
    problems: list[str] = []
    for src in pq["sources"]:
        name = src["label"]
        level = src.get("evidence_level")
        local_row = local.get(name) or {}
        source_row = sources.get(name) or {}
        item = {
            "label": name,
            "protein_per_100g": src["protein_per_100g"],
            "evidence_level": level,
            "evidence_note": src.get("evidence_note", ""),
            "fdc_id": src.get("fdc_id"),
        }
        if level == "usda_fdc":
            if not local_row:
                problems.append(f"{name}: 标记 usda_fdc 但本地营养库无同名条目")
            elif abs(float(local_row.get("protein_g", 0)) - float(src["protein_per_100g"])) > 0.001:
                problems.append(
                    f"{name}: 表值 {src['protein_per_100g']} 与本地 USDA 值 {local_row.get('protein_g')} 不一致"
                )
            if source_row.get("status") != "usda_matched" or str(source_row.get("fdc_id")) != str(src.get("fdc_id")):
                problems.append(f"{name}: food_sources 的 FDC 编号/状态不一致")
        elif level != "local_estimate":
            problems.append(f"{name}: 未知 evidence_level {level!r}")
        rows.append(item)
    counts = {
        "total": len(rows),
        "usda_fdc_verified": sum(1 for row in rows if row["evidence_level"] == "usda_fdc"),
        "local_estimate": sum(1 for row in rows if row["evidence_level"] == "local_estimate"),
    }
    result = {
        "summary": counts,
        "problems": problems,
        "rows": rows,
        "boundary": "USDA FDC 匹配仅用于每100g蛋白质数量级核对；份量换算与菜品总蛋白仍是课程估算，不构成医疗或营养权威意见。",
    }
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(output + "\n", encoding="utf-8")
    print(json.dumps({"summary": counts, "problems": problems}, ensure_ascii=False))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
