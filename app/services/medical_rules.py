"""慢病饮食规则：标签、上限、餐食风险提示、红黑榜与周度风险复盘。

这些规则是通用饮食参考（阈值可在常量中调整），不是临床处方；阈值和结果都要
标明“估算 / 仅供参考”。所有校验按用户自己的 chronic_tags 生效，没有标签不主动
做疾病判断。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlmodel import Session, select

from app.models import ExerciseLog, MealLog, User
from app.services.fitness import targets_for_user

CHRONIC_TAGS: dict[str, dict[str, Any]] = {
    "type2_diabetes": {
        "label": "2型糖尿病",
        "short": "糖尿病",
        "focus": "控糖：优先低 GI、少添加糖，主食粗细搭配，注意总量。",
        "limits": {"added_sugar_g": 25.0, "gi_high": 70},
    },
    "hypertension": {
        "label": "高血压",
        "short": "高血压",
        "focus": "控盐：少咸菜、加工肉和高盐调味，多用蒸煮凉拌。",
        "limits": {"sodium_mg": 2000.0},
    },
    "gout": {
        "label": "痛风",
        "short": "痛风",
        "focus": "控嘌呤：少动物内脏、浓汤和部分海鲜，保证饮水。",
        "limits": {"purine_mg": 400.0},
    },
    "hyperlipidemia": {
        "label": "高血脂",
        "short": "高血脂",
        "focus": "控脂：少油炸和肥肉，脂肪供能不超过全天的约 30%。",
        "limits": {"fat_energy_ratio": 0.30},
    },
}
CHRONIC_TAG_ALIASES = {
    "type2_diabetes": "type2_diabetes",
    "2型糖尿病": "type2_diabetes",
    "糖尿病": "type2_diabetes",
    "hypertension": "hypertension",
    "高血压": "hypertension",
    "gout": "gout",
    "痛风": "gout",
    "hyperlipidemia": "hyperlipidemia",
    "高血脂": "hyperlipidemia",
    "高脂血症": "hyperlipidemia",
}
MEDICAL_DISCLAIMER = "以上为通用饮食提醒，不构成医疗诊断或治疗方案；慢病、孕期、术后、用药或过敏体质请遵医嘱或咨询注册营养师。"
PURINE_LEVEL_MG = {"low": 30.0, "medium": 110.0, "high": 250.0}
PURINE_LABELS = {"low": "低", "medium": "中", "high": "高"}
# 糖尿病单餐血糖负荷（GL = 估算碳水 g × 估算 GI / 100）策略，两个阈值用途不同：
# - GL ≥ 20：常见“高 GL”分级，evaluate_meal 给教育性 warning（不是临床上限，也不否决餐单）；
# - 餐单规划护栏：每餐估算 GL ≤ 40（更宽的单餐份量护栏，防极端高 GL，由 fitness_plan 硬校验）。
DIABETES_MEAL_GL_WARN = 20.0
DIABETES_MEAL_GL_PLAN_MAX = 40.0


def estimate_meal_gl(carbs_g: float | None, gi_value: float | None) -> float | None:
    """按一餐估算碳水与 GI 计算 GL；缺少 GI 时返回 None（不把未知 GI 当作低 GL）。"""
    if carbs_g is None or gi_value is None:
        return None
    return round(max(0.0, float(carbs_g)) * float(gi_value) / 100.0, 1)


def normalize_chronic_tags(tags: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    for raw in tags or []:
        key = str(raw or "").strip()
        if not key:
            continue
        code = CHRONIC_TAG_ALIASES.get(key)
        if code is None:
            raise ValueError("慢病标签只能是 type2_diabetes、hypertension、gout、hyperlipidemia（或对应中文）")
        if code not in cleaned:
            cleaned.append(code)
    return cleaned


def chronic_labels(tags: list[str] | None) -> list[str]:
    return [CHRONIC_TAGS[tag]["label"] for tag in (tags or []) if tag in CHRONIC_TAGS]


def detect_chronic_tags(diagnoses: Iterable[str] | None) -> list[str]:
    """从已识别出的“确诊诊断”名称里映射到站内四种慢病标签。"""
    text = " ".join(str(item) for item in (diagnoses or []) if str(item).strip())
    if not text:
        return []
    found: set[str] = set()
    for alias, tag in sorted(
        CHRONIC_TAG_ALIASES.items(), key=lambda item: len(item[0]), reverse=True
    ):
        if alias in text:
            found.add(tag)
    return [tag for tag in CHRONIC_TAGS if tag in found]


def normalize_purine_level(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    return {"低": "low", "中": "medium", "高": "high"}.get(text, text) or None


def day_limits(user: User) -> dict[str, float | None]:
    """按用户慢病标签返回每日上限；无标签时全部 None。"""
    tags = [tag for tag in (user.chronic_tags or []) if tag in CHRONIC_TAGS]
    limits: dict[str, float | None] = {
        "sodium_mg": 2000.0 if "hypertension" in tags else None,
        "added_sugar_g": 25.0 if "type2_diabetes" in tags else None,
        "purine_mg": 400.0 if "gout" in tags else None,
        "gi_high": 70.0 if "type2_diabetes" in tags else None,
        "fat_g": None,
    }
    if "hyperlipidemia" in tags:
        targets = targets_for_user(user)
        # 与《成人高脂血症食养指南（2023）》的脂肪供能 20%–25% 上限对齐，不再放宽到 30%。
        limits["fat_g"] = round(targets["calorie_target_kcal"] * 0.25 / 9, 1) if targets else 60.0
    return limits


def log_purine_mg(log: MealLog) -> float:
    if log.purine_mg is not None:
        return max(0.0, float(log.purine_mg))
    level = normalize_purine_level(log.purine_level) or "low"
    return float(PURINE_LEVEL_MG.get(level, 30.0))


def day_totals(logs: list[MealLog]) -> dict[str, float]:
    return {
        "calories_kcal": round(sum(float(log.calories_kcal or 0) for log in logs), 1),
        "protein_g": round(sum(float(log.protein_g or 0) for log in logs), 1),
        "carbs_g": round(sum(float(log.carbs_g or 0) for log in logs), 1),
        "fat_g": round(sum(float(log.fat_g or 0) for log in logs), 1),
        "fiber_g": round(sum(float(log.fiber_g or 0) for log in logs), 1),
        "added_sugar_g": round(sum(float(log.added_sugar_g or 0) for log in logs), 1),
        "sodium_mg": round(sum(float(log.sodium_mg or 0) for log in logs), 1),
        "purine_mg": round(sum(log_purine_mg(log) for log in logs), 1),
    }


def _flag(code: str, level: str, tag: str, title: str, message: str) -> dict[str, str]:
    return {
        "code": code,
        "level": level,
        "tag": tag,
        "title": title,
        "message": message,
    }


def evaluate_meal(user: User, metrics: dict[str, Any], totals: dict[str, float]) -> list[dict[str, str]]:
    """给一餐（含进当天后的 totals）做风险校验，返回风险提示列表。

    metrics 需要至少包含：calories_kcal, protein_g, carbs_g, fat_g,
    added_sugar_g, sodium_mg, gi_value, purine_level。
    """
    tags = [tag for tag in (user.chronic_tags or []) if tag in CHRONIC_TAGS]
    if not tags:
        return []
    limits = day_limits(user)
    flags: list[dict[str, str]] = []
    gi = metrics.get("gi_value")
    sugar = float(metrics.get("added_sugar_g") or 0)
    sodium = float(metrics.get("sodium_mg") or 0)
    fat = float(metrics.get("fat_g") or 0)
    purine = metrics.get("purine_mg")
    if purine is None:
        purine = PURINE_LEVEL_MG.get(normalize_purine_level(metrics.get("purine_level")) or "low", 30.0)
    purine = float(purine)

    if "type2_diabetes" in tags:
        if gi is not None and float(gi) >= float(limits["gi_high"] or 70):
            flags.append(_flag("high_gi", "warning", "type2_diabetes", "高 GI 提醒",
                               f"该餐估算 GI {round(float(gi))}，偏高；控糖时优先低 GI 主食并控制份量。"))
        if sugar >= 10:
            flags.append(_flag("high_sugar", "warning", "type2_diabetes", "添加糖提醒",
                               f"该餐添加糖约 {sugar:.0f} g，偏多；含糖饮料、甜点和糖醋类尽量少选。"))
        if gi is not None:
            # 这里只对当前这一餐估算 GL；整日 GL 不作为诊断指标。
            # 调用方在“餐后累计”场景传入的 totals 是当天总量，因此用指标碳水估算本餐。
            raw_carbs = metrics.get("carbs_g")
            meal_carbs = float(raw_carbs) if raw_carbs is not None else float(totals.get("carbs_g") or 0)
            meal_gl = estimate_meal_gl(meal_carbs, gi)
            if meal_gl is not None and meal_gl >= DIABETES_MEAL_GL_WARN:
                flags.append(_flag("high_gl", "warning", "type2_diabetes", "高血糖负荷提醒",
                                   f"该餐估算 GL 约 {meal_gl:.0f}（碳水 {meal_carbs:.0f} g × GI {round(float(gi))}）；"
                                   "这是按份量估算的教育性提醒（≥20 为常见高 GL 分级，不是临床上限）。"
                                   "控糖时可优先减少主食份量、搭配蔬菜和蛋白质，或咨询注册营养师。"))
        if totals.get("added_sugar_g", 0) > float(limits["added_sugar_g"] or 25):
            flags.append(_flag("daily_sugar_exceeded", "danger", "type2_diabetes", "今日添加糖超上限",
                               f"今日添加糖约 {totals.get('added_sugar_g', 0):.0f} g，超过每日 {limits['added_sugar_g']:.0f} g 建议上限；后续尽量选无糖 / 低糖食物。"))
    if "hypertension" in tags:
        if sodium >= 600:
            flags.append(_flag("high_sodium", "warning", "hypertension", "高钠提醒",
                               f"该餐钠约 {sodium:.0f} mg，偏高；高血压饮食尽量少腌制、加工肉和高盐调味。"))
        if totals.get("sodium_mg", 0) > float(limits["sodium_mg"] or 2000):
            flags.append(_flag("daily_sodium_exceeded", "danger", "hypertension", "今日钠超上限",
                               f"今日钠约 {totals.get('sodium_mg', 0):.0f} mg，超过每日 {limits['sodium_mg']:.0f} mg 建议上限；后续尽量清淡。"))
    if "gout" in tags:
        level = normalize_purine_level(metrics.get("purine_level"))
        if level == "high" or purine >= 200:
            flags.append(_flag("high_purine", "warning", "gout", "高嘌呤提醒",
                               f"该餐嘌呤估算约 {purine:.0f} mg（{PURINE_LABELS.get(level or 'low', '估算')}）；痛风饮食尽量避开动物内脏、浓汤和部分海鲜，多喝水。"))
        if totals.get("purine_mg", 0) > float(limits["purine_mg"] or 400):
            flags.append(_flag("daily_purine_exceeded", "danger", "gout", "今日嘌呤超上限",
                               f"今日嘌呤估算约 {totals.get('purine_mg', 0):.0f} mg，超过每日 {limits['purine_mg']:.0f} mg 建议上限；后续选低嘌呤食物并咨询专业意见。"))
    if "hyperlipidemia" in tags:
        if fat >= 25:
            flags.append(_flag("high_fat", "warning", "hyperlipidemia", "高脂提醒",
                               f"该餐脂肪约 {fat:.0f} g，偏多；高血脂饮食尽量少油炸、肥肉和奶油点心。"))
        fat_limit = float(limits["fat_g"] or 60)
        if totals.get("fat_g", 0) > fat_limit:
            flags.append(_flag("daily_fat_exceeded", "danger", "hyperlipidemia", "今日脂肪超上限",
                               f"今日脂肪约 {totals.get('fat_g', 0):.1f} g，超过按目标热量估算的 {fat_limit:.0f} g 参考上限；后续注意控油。"))

    # 按 code 去重（保留第一条）
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for flag in flags:
        if flag["code"] not in seen:
            seen.add(flag["code"])
            unique.append(flag)
    return unique


def _normalize_day(value: datetime) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return value.astimezone(UTC).astimezone().date()


def build_risk_review(session: Session, user: User, end_day: date | None = None) -> dict[str, Any]:
    """最近 7 天慢病风险复盘：标记超限天数并给建议。"""
    tags = [tag for tag in (user.chronic_tags or []) if tag in CHRONIC_TAGS]
    end = end_day or datetime.now().astimezone().date()
    start = end - timedelta(days=6)
    from app.services.diet_stats import meal_logs_for_range

    logs = [
        log for log in meal_logs_for_range(session, user.id or 0, start, end)
        if start <= _normalize_day(log.eaten_at) <= end
    ]
    limits = day_limits(user)
    daily: list[dict[str, Any]] = []
    exceeded_counts: Counter[str] = Counter()
    for offset in range(7):
        day = start + timedelta(days=offset)
        day_logs = [log for log in logs if _normalize_day(log.eaten_at) == day]
        totals = day_totals(day_logs)
        exceeded: list[str] = []
        if limits["added_sugar_g"] is not None and totals["added_sugar_g"] > limits["added_sugar_g"]:
            exceeded.append("added_sugar_g")
        if limits["sodium_mg"] is not None and totals["sodium_mg"] > limits["sodium_mg"]:
            exceeded.append("sodium_mg")
        if limits["purine_mg"] is not None and totals["purine_mg"] > limits["purine_mg"]:
            exceeded.append("purine_mg")
        if limits["fat_g"] is not None and totals["fat_g"] > limits["fat_g"]:
            exceeded.append("fat_g")
        for key in exceeded:
            exceeded_counts[key] += 1
        high_flags: list[str] = []
        for log in day_logs:
            for flag in (log.risk_flags or []):
                if isinstance(flag, dict) and flag.get("level") == "warning":
                    high_flags.append(str(flag.get("code") or ""))
        if day_logs or exceeded:
            daily.append({
                "date": day.isoformat(),
                "meal_count": len(day_logs),
                "totals": totals,
                "exceeded": exceeded,
                "warning_count": len(high_flags),
                "high_risk_codes": sorted(set(high_flags)),
            })
    advice: list[str] = []
    if not tags:
        advice.append("先在档案里选择慢病标签（2型糖尿病 / 高血压 / 痛风 / 高血脂），才能按对应规则复盘。")
    else:
        for tag in tags:
            if tag == "type2_diabetes" and exceeded_counts["added_sugar_g"]:
                advice.append(f"本周有 {exceeded_counts['added_sugar_g']} 天添加糖超过 25 g，优先换掉含糖饮料和甜点。")
            if tag == "hypertension" and exceeded_counts["sodium_mg"]:
                advice.append(f"本周有 {exceeded_counts['sodium_mg']} 天钠超过 2000 mg，下一周少选腌制、加工肉和高盐外卖。")
            if tag == "gout" and exceeded_counts["purine_mg"]:
                advice.append(f"本周有 {exceeded_counts['purine_mg']} 天嘌呤估算超过 400 mg，注意动物内脏、浓汤与部分海鲜。")
            if tag == "hyperlipidemia" and exceeded_counts["fat_g"]:
                advice.append(f"本周有 {exceeded_counts['fat_g']} 天脂肪超过参考上限，下一周减少油炸与肥肉。")
            advice.append(CHRONIC_TAGS[tag]["focus"])
    if tags and not any(exceeded_counts.values()):
        advice.append("本周没有触发慢病上限超限，继续保持；记录不足的天数不代表饮食安全。")
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "tags": tags,
        "tag_labels": chronic_labels(tags),
        "enabled": bool(tags),
        "limits": limits,
        "days": daily,
        "exceeded_days": {
            "added_sugar_g": exceeded_counts["added_sugar_g"],
            "sodium_mg": exceeded_counts["sodium_mg"],
            "purine_mg": exceeded_counts["purine_mg"],
            "fat_g": exceeded_counts["fat_g"],
        },
        "advice": advice,
        "disclaimer": MEDICAL_DISCLAIMER,
    }


def build_red_black_lists(session: Session, user: User) -> dict[str, Any]:
    tags = [tag for tag in (user.chronic_tags or []) if tag in CHRONIC_TAGS]
    if not tags:
        return {"enabled": False, "tags": [], "message": "先在档案里选择慢病标签，再查看红黑榜。"}
    from app.services.food_nutrition import catalog_rows

    foods = catalog_rows(session)
    result: list[dict[str, Any]] = []
    for tag in tags:
        red: list[dict[str, str]] = []
        black: list[dict[str, str]] = []
        for food in foods:
            # “相对更适合”不等于“随便吃”：高钠加工品、高脂、高嘌呤、高糖一律不做红榜。
            red_safe = (
                float(food.sodium_mg or 0) < 600
                and float(food.fat_g or 0) < 20
                and food.purine_level != "high"
                and float(food.added_sugar_g or 0) < 15
            )
            if tag == "type2_diabetes":
                if food.added_sugar_g >= 15 or (food.gi_value or 0) >= 70:
                    black.append({"name": food.food_name, "reason": f"添加糖 {food.added_sugar_g:g} g/100g，GI {food.gi_value}"})
                elif red_safe and food.added_sugar_g <= 5 and food.gi_value and 0 < food.gi_value <= 55:
                    red.append({"name": food.food_name, "reason": f"GI {food.gi_value}，添加糖 {food.added_sugar_g:g} g/100g"})
            elif tag == "hypertension":
                if food.sodium_mg >= 600:
                    black.append({"name": food.food_name, "reason": f"钠 {food.sodium_mg:g} mg/100g，偏高"})
                elif red_safe and food.sodium_mg <= 120 and food.food_group in {"vegetable", "fruit", "whole_grain", "dairy", "protein"}:
                    red.append({"name": food.food_name, "reason": f"钠 {food.sodium_mg:g} mg/100g，偏低"})
            elif tag == "gout":
                if food.purine_level == "high":
                    black.append({"name": food.food_name, "reason": f"嘌呤 {food.purine_mg:g} mg/100g（高）"})
                elif red_safe and food.purine_level == "low" and (food.protein_g >= 5 or food.food_group in {"vegetable", "fruit", "dairy", "whole_grain"}):
                    red.append({"name": food.food_name, "reason": f"嘌呤 {food.purine_mg:g} mg/100g（低）"})
            elif tag == "hyperlipidemia":
                if food.fat_g >= 20:
                    black.append({"name": food.food_name, "reason": f"脂肪 {food.fat_g:g} g/100g，偏高"})
                elif red_safe and food.fat_g <= 5 and food.food_group in {"vegetable", "fruit", "whole_grain", "dairy", "protein"}:
                    red.append({"name": food.food_name, "reason": f"脂肪 {food.fat_g:g} g/100g，偏低"})
        # 每类控制到可读数量（保留营养库中的前若干项，按名称稳定排序）
        red.sort(key=lambda row: row["name"])
        black.sort(key=lambda row: row["name"])
        result.append({
            "tag": tag,
            "label": CHRONIC_TAGS[tag]["label"],
            "focus": CHRONIC_TAGS[tag]["focus"],
            "red": red[:20],
            "black": black[:20],
        })
    # 多病共存：任一标签判黑的食物不得同时出现在任何标签的“红榜”。
    black_names = {item["name"] for group in result for item in group["black"]}
    for group in result:
        group["red"] = [item for item in group["red"] if item["name"] not in black_names]
    return {
        "enabled": True,
        "tags": tags,
        "lists": result,
        "note": "红榜为相对更适合的常见食材、黑榜为需限制的常见食材；数值来自本地食物营养估计表，需按份量判断。",
        "disclaimer": MEDICAL_DISCLAIMER,
    }


def meal_order_advice(user: User) -> list[str]:
    tags = [tag for tag in (user.chronic_tags or []) if tag in CHRONIC_TAGS]
    advice = ["进餐顺序：先吃蔬菜，再吃蛋白质（鱼禽蛋豆肉），最后吃主食，细嚼慢咽。"]
    if "type2_diabetes" in tags:
        advice.append("控糖：先蔬菜后蛋白再主食；主食粗细搭配、控制总量，水果放两餐之间并控制份量。")
    if "hypertension" in tags:
        advice.append("控盐：少喝菜汤、少蘸酱，多用醋、花椒、香菇等天然味道；每日钠不超过约 2000 mg。")
    if "gout" in tags:
        advice.append("痛风：少动物内脏、浓汤和啤酒，多喝水；急性期或用药期请遵医嘱。")
    if "hyperlipidemia" in tags:
        advice.append("控脂：清蒸、白灼替代油炸，选瘦肉、鱼豆和低脂奶，少吃肥肉、动物油和奶油点心。")
    advice.append("以上是通用饮食建议，不替代医生或注册营养师的个体化方案。")
    return advice


def extreme_diet_warnings(session: Session, user: User, day: date) -> list[dict[str, str]]:
    """减脂 / 减肥档连续 3 天摄入低于 BMR 时预警。"""
    if (user.goal or "") not in {"lose_fat", "lose_weight"}:
        return []
    targets = targets_for_user(user)
    if not targets:
        return []
    bmr = float(targets.get("bmr") or 0)
    if bmr <= 0:
        return []
    from app.services.diet_stats import meal_logs_for_range

    logs = meal_logs_for_range(session, user.id or 0, day - timedelta(days=2), day)
    for offset in range(3):
        current = day - timedelta(days=offset)
        total = sum(float(log.calories_kcal or 0) for log in logs if _normalize_day(log.eaten_at) == current)
        if total <= 0 or total >= bmr:
            return []
    return [{
        "code": "extreme_deficit",
        "level": "warning",
        "title": "连续低热量预警",
        "message": f"你已连续 3 天摄入低于基础代谢（{round(bmr)} kcal/天）；长期极端节食有健康风险，请适当增加摄入并咨询注册营养师或医生，不建议继续压低热量。",
    }]


def exercise_burn_for_day(session: Session, user: User, day: date) -> float:
    """当日运动消耗（kcal），仅统计有记录的；目前用于额度调整。"""
    from app.services.diet_stats import day_bounds_utc

    start_utc, end_utc = day_bounds_utc(day)
    logs = session.exec(
        select(ExerciseLog).where(
            ExerciseLog.user_id == user.id,
            ExerciseLog.logged_at >= start_utc,
            ExerciseLog.logged_at < end_utc,
        )
    ).all()
    return round(sum(float(row.calories_burned or 0) for row in logs), 1)


def evaluate_day_totals(user: User, totals: dict[str, float]) -> list[dict[str, str]]:
    """只评估整日上限（不重复评估单餐阈值）；餐单生成/日志共用。"""
    tags = [tag for tag in (user.chronic_tags or []) if tag in CHRONIC_TAGS]
    limits = day_limits(user)
    flags: list[dict[str, str]] = []
    # 一般膳食参考也应提醒（不是诊断）：成人每日钠约≤2000mg（食盐≤5g）、添加糖宜≤25g。
    if "hypertension" not in tags and float(totals.get("sodium_mg", 0)) > 2000:
        flags.append(_flag("general_sodium_high", "warning", "general", "钠摄入偏高",
                           f"今日钠约 {totals.get('sodium_mg', 0):.0f} mg，高于常见成人参考值（约 2000 mg）；可少盐、少酱油和腌制食品。"))
    if "type2_diabetes" not in tags and float(totals.get("added_sugar_g", 0)) > 25:
        flags.append(_flag("general_sugar_high", "warning", "general", "添加糖偏多",
                           f"今日添加糖约 {totals.get('added_sugar_g', 0):.0f} g，高于常见成人每日宜≤25 g的参考；少喝甜饮、少吃甜点。"))
    if not tags:
        return flags
    if "type2_diabetes" in tags and float(totals.get("added_sugar_g", 0)) > float(limits["added_sugar_g"] or 25):
        flags.append(_flag("daily_sugar_exceeded", "danger", "type2_diabetes", "今日添加糖超上限",
                           f"今日添加糖约 {totals.get('added_sugar_g', 0):.0f} g，超过每日 {limits['added_sugar_g']:.0f} g 建议上限；后续尽量选无糖 / 低糖食物。"))
    if "hypertension" in tags and float(totals.get("sodium_mg", 0)) > float(limits["sodium_mg"] or 2000):
        flags.append(_flag("daily_sodium_exceeded", "danger", "hypertension", "今日钠超上限",
                           f"今日钠约 {totals.get('sodium_mg', 0):.0f} mg，超过每日 {limits['sodium_mg']:.0f} mg 建议上限；后续尽量清淡。"))
    if "gout" in tags and float(totals.get("purine_mg", 0)) > float(limits["purine_mg"] or 400):
        flags.append(_flag("daily_purine_exceeded", "danger", "gout", "今日嘌呤超上限",
                           f"今日嘌呤估算约 {totals.get('purine_mg', 0):.0f} mg，超过每日 {limits['purine_mg']:.0f} mg 建议上限；后续选低嘌呤食物并咨询专业意见。"))
    if "hyperlipidemia" in tags and float(totals.get("fat_g", 0)) > float(limits["fat_g"] or 60):
        flags.append(_flag("daily_fat_exceeded", "danger", "hyperlipidemia", "今日脂肪超上限",
                           f"今日脂肪约 {totals.get('fat_g', 0):.1f} g，超过按目标热量估算的 {limits['fat_g']:.0f} g 参考上限；后续注意控油。"))
    return flags


def recipe_risk_flags(session: Session, user: User, recipe: Any, *, profile: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """按菜谱的估算营养给慢病用户打风险提示（生成 / 推荐 / 餐单共用）。"""
    if not (user.chronic_tags or []):
        return []
    from app.services.food_nutrition import estimate_dish_profile

    if profile is None:
        profile = estimate_dish_profile(
            session,
            str(getattr(recipe, "title", "") or ""),
            calories_kcal=float(getattr(recipe, "calories_kcal", 0) or 0),
            protein_g=float(getattr(recipe, "protein_g", 0) or 0),
            carbs_g=getattr(recipe, "carbs_g", None),
            fat_g=getattr(recipe, "fat_g", None),
        )
    totals = {
        "calories_kcal": float(getattr(recipe, "calories_kcal", 0) or 0),
        "protein_g": float(getattr(recipe, "protein_g", 0) or 0),
        "carbs_g": float(profile["carbs_g"]),
        "fat_g": float(profile["fat_g"]),
        "fiber_g": float(profile["fiber_g"]),
        "added_sugar_g": float(profile["added_sugar_g"]),
        "sodium_mg": float(profile["sodium_mg"]),
        "purine_mg": float(profile.get("purine_mg") or PURINE_LEVEL_MG.get(str(profile["purine_level"]), 30.0)),
    }
    return evaluate_meal(
        user,
        {
            **profile,
            "calories_kcal": totals["calories_kcal"],
            "protein_g": totals["protein_g"],
            "purine_mg": totals["purine_mg"],
        },
        totals,
    )
