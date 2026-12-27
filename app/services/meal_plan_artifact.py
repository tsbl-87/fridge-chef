"""餐单卡片载荷：把 build_meal_plan 的结果裁剪成前端可渲染、可持久化的结构。

完整周计划很大（7 天 × 每餐 20+ 字段），既不适合塞进聊天消息，也会被
tool_result_to_json 的 12K 截断。这里统一产出两类数据：

- build_meal_plan_artifact：给卡片与数据库的结构化精简结果（不含内部份数）；
- meal_plan_model_summary：给 LLM 的紧凑摘要，保证 7 天菜名完整可读。
"""

from __future__ import annotations

from datetime import date
from typing import Any

_MACRO_KEYS = ("calories_kcal", "protein_g", "carbs_g", "fat_g")
_PREFERENCE_LABELS = {"budget": "省钱平价", "quick": "快手省时", "light": "低卡清淡"}


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return round(value, 1) if isinstance(value, float) else value
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return round(parsed, 1)


def _slim_macros(source: Any) -> dict[str, float | int | None]:
    source = source if isinstance(source, dict) else {}
    return {key: _number(source.get(key)) for key in _MACRO_KEYS}


def _slim_targets(source: Any) -> dict[str, float | int | None]:
    source = source if isinstance(source, dict) else {}
    return {
        "calories_kcal": _number(source.get("calories_kcal", source.get("daily_calories_kcal"))),
        "protein_g": _number(source.get("protein_g")),
        "carbs_g": _number(source.get("carbs_g")),
        "fat_g": _number(source.get("fat_g")),
    }


def _slim_warning(item: Any) -> dict[str, str] | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("title") or "").strip()
    message = str(item.get("message") or "").strip()
    if not title and not message:
        return None
    return {
        "level": str(item.get("level") or "warning"),
        "title": title[:80],
        "message": message[:280],
    }


def _slim_meals(meals: Any) -> list[dict[str, Any]]:
    if not isinstance(meals, list):
        return []
    slim: list[dict[str, Any]] = []
    for meal in meals:
        if not isinstance(meal, dict):
            continue
        tags = [str(tag) for tag in (meal.get("tags") or []) if str(tag).strip()]
        recipe_id = meal.get("recipe_id")
        try:
            if recipe_id is not None and int(recipe_id) < 0:
                recipe_id = None
        except (TypeError, ValueError):
            recipe_id = None
        slim.append({
            "slot": str(meal.get("slot") or ""),
            "slot_label": str(meal.get("slot_label") or ""),
            "recipe_id": recipe_id,
            "title": str(meal.get("title") or ""),
            "calories_kcal": _number(meal.get("calories_kcal")),
            "protein_g": _number(meal.get("protein_g")),
            "time_minutes": meal.get("time_minutes"),
            "difficulty": meal.get("difficulty"),
            "tier": meal.get("tier"),
            "tier_label": meal.get("tier_label"),
            "is_favorite": bool(meal.get("is_favorite")),
            "reason": str(meal.get("reason") or "")[:120],
            "tags": tags[:4],
        })
    return slim


def _reference_fields(result: dict[str, Any]) -> dict[str, Any]:
    reference = bool(result.get("reference_profile"))
    return {
        "reference_profile": reference,
        "reference_profile_note": str(result.get("reference_profile_note") or "")[:240]
        if reference else "",
    }


def _collect_warnings(warnings: Any, limit: int = 4) -> list[dict[str, str]]:
    collected: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in warnings if isinstance(warnings, list) else []:
        slim = _slim_warning(item)
        if slim is None:
            continue
        key = (slim["title"], slim["message"])
        if key in seen:
            continue
        seen.add(key)
        collected.append(slim)
        if len(collected) >= limit:
            break
    return collected


def _slim_shopping(shopping: Any) -> dict[str, Any] | None:
    if not isinstance(shopping, dict):
        return None
    items = shopping.get("items")
    if not isinstance(items, list) or not items:
        return None
    slim_items: list[dict[str, Any]] = []
    for item in items[:80]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        slim_items.append({
            "name": name,
            "amount": str(item.get("amount") or "").strip(),
            "unit": str(item.get("unit") or "").strip(),
            "in_pantry": bool(item.get("in_pantry")),
        })
    if not slim_items:
        return None
    return {
        "count": len(items),
        "items": slim_items,
        "need_to_buy_count": len(shopping.get("need_to_buy") or []),
        "truncated": len(items) > len(slim_items),
    }


def build_meal_plan_artifact(result: Any) -> dict[str, Any] | None:
    """把单餐/单日/周度计划转成卡片载荷；无法识别或失败时返回 None。"""
    if not isinstance(result, dict) or result.get("error"):
        return None
    scope = result.get("scope") or ("week" if result.get("days") else "day")
    if scope == "week":
        days: list[dict[str, Any]] = []
        all_warnings: list[Any] = []
        for index, day in enumerate(result.get("days") or []):
            if not isinstance(day, dict):
                continue
            checks = day.get("plan_checks") if isinstance(day.get("plan_checks"), dict) else {}
            warnings = day.get("health_warnings") if isinstance(day.get("health_warnings"), list) else []
            all_warnings.extend(warnings)
            days.append({
                "date": str(day.get("date") or ""),
                "weekday": index,
                "weekday_label": str(day.get("weekday_label") or ""),
            "day_type": day.get("day_type"),
            "day_type_label": day.get("day_type_label"),
            "meals": _slim_meals(day.get("meals")),
                "totals": _slim_macros(day.get("totals")),
                "targets": _slim_targets(day.get("targets")),
                "target_achieved": bool(checks.get("target_achieved")),
                "partial": bool(checks.get("partial")),
                "warnings": _collect_warnings(warnings, limit=2),
            })
        if not days:
            return None
        artifact: dict[str, Any] = {
            "version": 1,
            "scope": "week",
            "start_date": result.get("start_date"),
            "end_date": result.get("end_date"),
            "days": days,
            "average_totals": _slim_macros(result.get("average_totals")),
            "targets": _slim_targets(result.get("targets")),
            "overall_status": result.get("overall_status"),
            "training_days_per_week": result.get("training_days_per_week"),
            "variety_limited": bool(result.get("variety_limited")),
            "variety_note": str(result.get("variety_note") or "")[:240],
            "warnings": _collect_warnings(all_warnings),
            "note": str(result.get("note") or "")[:240],
            "disclaimer": str(result.get("disclaimer") or "")[:240],
            "planner": str(result.get("planner") or ""),
            "unique_recipe_count": result.get("unique_recipe_count"),
            "total_recipe_items": result.get("total_recipe_items"),
            "applied_preferences": [
                label for code, label in _PREFERENCE_LABELS.items()
                if code in (result.get("applied_preferences") or [])
            ],
            "shopping": _slim_shopping(result.get("shopping_list")),
            **_reference_fields(result),
        }
        return artifact

    meals = _slim_meals(result.get("meals"))
    if not meals:
        return None
    checks = result.get("plan_checks") if isinstance(result.get("plan_checks"), dict) else {}
    day_type_label = result.get("day_type_label")
    artifact = {
        "version": 1,
        "scope": scope if scope in {"day", "meal"} else "day",
        "date": date.today().isoformat(),
        "title": str(result.get("title") or ("单餐" if scope == "meal" else "今日餐单")),
        "day_type": result.get("day_type"),
        "day_type_label": day_type_label,
        "meals": meals,
        "totals": _slim_macros(result.get("totals")),
        "targets": _slim_targets(result.get("targets")),
        "target_achieved": bool(checks.get("target_achieved")),
        "partial": bool(checks.get("partial")),
        "warnings": _collect_warnings(result.get("health_warnings")),
        "advice": [str(item) for item in (result.get("advice") or []) if str(item).strip()][:4],
        "note": str(result.get("note") or "")[:240],
        "disclaimer": str(result.get("disclaimer") or "")[:240],
        "shopping": _slim_shopping(result.get("shopping_list")),
        **_reference_fields(result),
    }
    return artifact


def meal_plan_model_summary(result: Any) -> dict[str, Any] | None:
    """给 LLM 的紧凑周计划摘要：只保留菜名与关键数字，保证不被截断。"""
    if not isinstance(result, dict) or result.get("error"):
        return None
    if result.get("scope") == "week" or isinstance(result.get("days"), list):
        days: list[dict[str, Any]] = []
        warnings: list[dict[str, str]] = []
        slot_order = ("breakfast", "lunch", "dinner", "snack", "pre_workout", "post_workout")

        def grouped_meals(meals: Any) -> list[dict[str, Any]]:
            groups: dict[str, dict[str, Any]] = {}
            for item in meals if isinstance(meals, list) else []:
                if not isinstance(item, dict):
                    continue
                slot = str(item.get("slot") or "")
                label = str(item.get("slot_label") or slot)
                group = groups.setdefault(
                    slot, {"餐次": label, "菜": []}
                )
                group["菜"].append({
                    "菜名": item.get("title"),
                    "热量": item.get("calories_kcal"),
                    "蛋白质": item.get("protein_g"),
                })
            ordered_keys = [slot for slot in slot_order if slot in groups]
            ordered_keys.extend(key for key in groups if key not in ordered_keys)
            return [groups[key] for key in ordered_keys]

        for day in result.get("days") or []:
            if not isinstance(day, dict):
                continue
            warnings.extend(_collect_warnings(day.get("health_warnings"), limit=2))
            days.append({
                "日期": day.get("date"),
                "类型": day.get("day_type_label") or day.get("day_type"),
                "餐": grouped_meals(day.get("meals")),
                "合计": _slim_macros(day.get("totals")),
            })
        if not days:
            return None
        reference = _reference_fields(result)
        summary: dict[str, Any] = {
            "范围": "周计划",
            "开始日期": result.get("start_date"),
            "结束日期": result.get("end_date"),
            "天数": len(days),
            "日均": _slim_macros(result.get("average_totals")),
            "状态": result.get("overall_status"),
            "每日": days,
            "提醒": _collect_warnings(warnings, limit=4),
            "说明": result.get("note"),
            "免责声明": result.get("disclaimer"),
            "菜式数量": result.get("unique_recipe_count"),
            "提示": "营养数字为估算；回答中不要逐日罗列全部菜名，界面卡片已展示完整餐单。",
        }
        shopping = _slim_shopping(result.get("shopping_list"))
        if shopping:
            summary["采购清单"] = {
                "条目数": shopping["count"],
                "需采购": shopping.get("need_to_buy_count"),
                "前几项": [item["name"] for item in shopping["items"][:8]],
            }
        if not reference["reference_profile"]:
            summary["目标"] = _slim_targets(result.get("targets"))
        if reference["reference_profile"]:
            summary["参考档案说明"] = reference["reference_profile_note"]
            summary["参考模式说明"] = "按参考画像的日常搭配思路生成，不按画像精确热量目标配比；不要拿目标热量对比说偏高或偏低。"
        applied = [
            label for code, label in _PREFERENCE_LABELS.items()
            if code in (result.get("applied_preferences") or [])
        ]
        if applied:
            summary["已应用偏好"] = applied
        return summary

    grouped: dict[str, dict[str, Any]] = {}
    for meal in result.get("meals") or []:
        if not isinstance(meal, dict):
            continue
        slot = str(meal.get("slot") or "")
        label = str(meal.get("slot_label") or slot)
        group = grouped.setdefault(slot, {"餐次": label, "菜": []})
        group["菜"].append({
            "菜名": meal.get("title"),
            "热量": meal.get("calories_kcal"),
            "蛋白质": meal.get("protein_g"),
        })
    if not grouped:
        return None
    summary = {
        "范围": "单日餐单" if result.get("scope") == "day" else "单餐",
        "日期": date.today().isoformat(),
        "餐": list(grouped.values()),
        "合计": _slim_macros(result.get("totals")),
        "提醒": _collect_warnings(result.get("health_warnings")),
        "免责声明": result.get("disclaimer"),
        "提示": "营养数字为估算；回答中不要逐项复述全部菜名，界面卡片已展示完整餐单。",
    }
    reference = _reference_fields(result)
    if reference["reference_profile"]:
        summary["参考档案说明"] = reference["reference_profile_note"]
    return summary


def meal_plan_fallback_text(artifact: Any) -> str:
    """模型不可用时的确定性说明文字（卡片仍由结构化载荷渲染）。"""
    if not isinstance(artifact, dict):
        return ""
    scope = artifact.get("scope")
    if scope == "week":
        days = artifact.get("days") or []
        avg = artifact.get("average_totals") or {}
        preferences = artifact.get("applied_preferences") or []
        unique = artifact.get("unique_recipe_count")
        header = (
            f"已为你生成 {artifact.get('start_date') or ''} 至 {artifact.get('end_date') or ''} 的 "
            f"{len(days)} 天餐单，每天三餐"
        )
        if unique:
            header += f"，共 {unique} 种菜"
        header += "。"
        lines = [
            header,
        ]
        if preferences:
            lines.append("已按「" + "、".join(str(item) for item in preferences) + "」偏好筛选。")
        lines.extend([
            f"日均约 {avg.get('calories_kcal') or '—'} kcal、蛋白质约 {avg.get('protein_g') or '—'} g（估算）。",
            "肉类可以周末按每次用量分装冷冻，绿叶菜按需购买更新鲜；主食可按自己的食量微调。",
            "完整的一周菜单在下方卡片里：点菜名可看做法，也可以导出表格、复制餐单，"
            "或点「更省钱 / 更快手 / 低卡一点 / 换一批」调整。",
        ])
        note = artifact.get("reference_profile_note")
        if note:
            lines.append(str(note))
        disclaimer = artifact.get("disclaimer")
        if disclaimer:
            lines.append(str(disclaimer))
        return "\n".join(lines)
    meals = artifact.get("meals") or []
    totals = artifact.get("totals") or {}
    lines = [f"已为你生成餐单（{len(meals)} 餐），详情见下方卡片。",
             f"合计约 {totals.get('calories_kcal') or '—'} kcal、蛋白质约 {totals.get('protein_g') or '—'} g（估算）。"]
    note = artifact.get("reference_profile_note")
    if note:
        lines.append(str(note))
    disclaimer = artifact.get("disclaimer")
    if disclaimer:
        lines.append(str(disclaimer))
    return "\n".join(lines)
