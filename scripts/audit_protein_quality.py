"""核对 data/protein_quality.json 的证据标记与本地食物营养库/USDA 检索台账是否一致。

三类证据：
- usda_fdc：同名食材与 USDA FoodData Central 对齐。优先核对本地 food_nutrition.json
  的同名值与 food_sources.json 的 FDC 编号；本地库没有的新增项核对 usda-protein-lookup.json。
- usda_fdc_proxy：以 FDC 条目作为代表值（如通用“鸡肉”用去皮鸡肉），台账必须标 proxy，说明写在 evidence_note。
- cn_cdc：中国疾控中心营养与健康所食物营养成分查询平台的页面逐项核对，记录页面 id 与 URL。
- local_estimate：课程估算，不声称权威核验。
本脚本只读数据文件；输出可写到 --out 供证据留档。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUALITY = ROOT / "data" / "protein_quality.json"
NUTRITION = ROOT / "test_support" / "fixtures" / "food_nutrition.json"
SOURCES = ROOT / "test_support" / "fixtures" / "food_sources.json"
LOOKUP = ROOT / "evaluation" / "results" / "usda-protein-lookup.json"
CNCDC_LOOKUP = ROOT / "evaluation" / "results" / "cncdc-protein-lookup.json"


def _same_value(a: object, b: object) -> bool:
    return abs(float(a) - float(b)) <= 0.001  # type: ignore[arg-type]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    pq = json.loads(QUALITY.read_text(encoding="utf-8"))
    local = {row["food_name"]: row for row in json.loads(NUTRITION.read_text(encoding="utf-8"))}
    sources = json.loads(SOURCES.read_text(encoding="utf-8")).get("foods", {})
    lookup = json.loads(LOOKUP.read_text(encoding="utf-8"))["entries"]
    cncdc = json.loads(CNCDC_LOOKUP.read_text(encoding="utf-8"))["entries"]
    rows = []
    problems: list[str] = []
    for src in pq["sources"]:
        name = src["label"]
        key = src.get("key", "")
        level = src.get("evidence_level")
        local_row = local.get(name) or {}
        source_row = sources.get(name) or {}
        item = {
            "key": key,
            "label": name,
            "protein_per_100g": src["protein_per_100g"],
            "evidence_level": level,
            "evidence_note": src.get("evidence_note", ""),
            "fdc_id": src.get("fdc_id"),
            "evidence_description": src.get("evidence_description"),
        }
        if level in {"usda_fdc", "usda_fdc_proxy"}:
            if not src.get("fdc_id") or not src.get("evidence_note"):
                problems.append(f"{name}: {level} 缺 fdc_id 或 evidence_note")
            used_local = False
            if local_row and source_row.get("status") == "usda_matched":
                used_local = True
                if not _same_value(local_row.get("protein_g", 0), src["protein_per_100g"]):
                    problems.append(
                        f"{name}: 表值 {src['protein_per_100g']} 与本地 USDA 值 {local_row.get('protein_g')} 不一致"
                    )
                if str(source_row.get("fdc_id")) != str(src.get("fdc_id")):
                    problems.append(f"{name}: food_sources 的 FDC 编号/状态不一致")
            if not used_local:
                entry = lookup.get(key)
                if not entry:
                    problems.append(f"{name}: 标记 {level} 但本地库无同名条目，且检索台账没有该 key")
                    continue
                if str(entry.get("fdc_id")) != str(src.get("fdc_id")):
                    problems.append(f"{name}: 检索台账 FDC 编号与表不一致")
                if not _same_value(entry.get("protein_per_100g", 0), src["protein_per_100g"]):
                    problems.append(f"{name}: 检索台账蛋白值与表不一致")
                if entry.get("description") != src.get("evidence_description"):
                    problems.append(f"{name}: 检索台账描述与表不一致")
                expected = "proxy" if level == "usda_fdc_proxy" else "direct"
                if entry.get("classification") != expected:
                    problems.append(f"{name}: 证据级别 {level} 与台账分类 {entry.get('classification')} 不一致")
                if level == "usda_fdc_proxy" and "代理" not in src.get("evidence_note", ""):
                    problems.append(f"{name}: proxy 证据说明必须写明代理差异")
        elif level == "cn_cdc":
            entry = cncdc.get(key)
            if not entry:
                problems.append(f"{name}: 标记 cn_cdc 但中国食物成分表台账没有该 key")
            else:
                if str(entry.get("evidence_id")) != str(src.get("evidence_id")):
                    problems.append(f"{name}: cn_cdc 页面编号与台账不一致")
                if not _same_value(entry.get("protein_per_100g", 0), src["protein_per_100g"]):
                    problems.append(f"{name}: cn_cdc 蛋白值与台账不一致")
                if entry.get("url") != src.get("evidence_url"):
                    problems.append(f"{name}: cn_cdc 来源 URL 与台账不一致")
                if src.get("fdc_id"):
                    problems.append(f"{name}: cn_cdc 不应带 fdc_id")
        elif level == "local_estimate":
            if src.get("fdc_id"):
                problems.append(f"{name}: local_estimate 不应带 fdc_id")
        else:
            problems.append(f"{name}: 未知 evidence_level {level!r}")
        rows.append(item)
    counts = {
        "total": len(rows),
        "usda_fdc_verified": sum(1 for row in rows if row["evidence_level"] == "usda_fdc"),
        "usda_fdc_proxy": sum(1 for row in rows if row["evidence_level"] == "usda_fdc_proxy"),
        "cn_cdc": sum(1 for row in rows if row["evidence_level"] == "cn_cdc"),
        "local_estimate": sum(1 for row in rows if row["evidence_level"] == "local_estimate"),
    }
    declared = pq.get("evidence_summary", {})
    for key in ("usda_fdc", "usda_fdc_proxy", "cn_cdc", "local_estimate"):
        if declared.get(key) != counts[{"usda_fdc": "usda_fdc_verified"}.get(key, key)]:
            problems.append(f"evidence_summary.{key} 与实际计数不一致")
    result = {
        "summary": counts,
        "problems": problems,
        "rows": rows,
        "boundary": (
            "usda_fdc/usda_fdc_proxy 仅用于每100g蛋白质数量级核对与代理说明；"
            "份量换算与菜品总蛋白仍是课程估算；USDA FDC proxy 与 cn_cdc 属来源可追溯但非个体化检测，不构成医疗或营养权威意见。"
        ),
    }
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(output + "\n", encoding="utf-8")
    print(json.dumps({"summary": counts, "problems": problems}, ensure_ascii=False))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
