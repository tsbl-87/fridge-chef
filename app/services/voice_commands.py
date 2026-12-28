"""语音快捷指令：口述记一餐的本地解析、进度回答与朗读脚本。

语音识别只给文字（没有可靠的逐词置信度），这里用“明确关键词 + 本地食物库”做保守解析：
识别到常见食物才入账，否则请用户改文字或补充信息，不猜。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, or_, select

from app.models import Recipe, User
from app.services.food_nutrition import find_food

MEAL_LABELS = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐", "snack": "加餐"}
MEAL_WORDS = (
    ("早餐", "breakfast"), ("早饭", "breakfast"), ("早上", "breakfast"),
    ("午餐", "lunch"), ("午饭", "lunch"), ("中午", "lunch"),
    ("晚餐", "dinner"), ("晚饭", "dinner"), ("晚上", "dinner"),
    ("加餐", "snack"), ("零食", "snack"), ("夜宵", "snack"),
)
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_number(text: str) -> float | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", raw):
        return float(raw)
    if "半" == raw:
        return 0.5
    if "十" in raw:
        left, _, right = raw.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return float(tens * 10 + ones)
    value = 0.0
    for ch in raw:
        if ch not in _CN_DIGITS:
            return None
        value = value * 10 + _CN_DIGITS[ch]
    return value


def _infer_meal_type(message: str) -> str:
    for word, code in MEAL_WORDS:
        if word in message:
            return code
    hour = datetime.now().hour
    if hour < 10:
        return "breakfast"
    if hour < 15:
        return "lunch"
    if hour < 21:
        return "dinner"
    return "snack"


def _clean_food_name(name: str) -> str:
    text = re.sub(r"[的了哦呢吧呀啊！!。.?？~～]+$", "", name.strip())
    text = re.sub(r"^(一个|一些|一点|半|这|那)", "", text)
    return text.strip()


def _unit_grams(unit: str, serving_grams: float) -> float:
    unit = unit.strip().lower()
    mapping = {
        "克": 1.0, "g": 1.0, "千克": 1000.0, "公斤": 1000.0, "kg": 1000.0,
        "毫升": 1.0, "ml": 1.0, "杯": 250.0, "瓶": 500.0, "碗": 250.0,
        "份": serving_grams or 100.0, "个": serving_grams or 100.0, "只": serving_grams or 100.0,
        "颗": serving_grams or 100.0, "片": 20.0, "根": 80.0, "块": 30.0,
        "勺": 10.0, "小勺": 5.0, "汤匙": 15.0,
    }
    return mapping.get(unit, serving_grams or 100.0)


_WEIGHT_UNITS = {"克", "g", "千克", "公斤", "kg", "毫升", "ml"}
_COUNT_UNITS = ("个", "只", "颗", "杯", "瓶", "碗", "份", "片", "根", "块", "把", "勺", "小勺", "汤匙")


def _recipe_grams_per_serving(recipe: Recipe) -> float:
    """按菜谱用料估算每份总重量（只在把「克/毫升」口述换算成份数时用，粗略但量级正确）。"""
    from app.services.recipe_helper import _parse_amount

    total = 0.0
    for item in recipe.ingredients or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        qty, suffix = _parse_amount(str(item.get("amount") or ""))
        unit = (str(item.get("unit") or suffix or "").strip().lower())
        if qty is None:
            total += 100.0
            continue
        if unit in {"克", "g"}:
            total += qty
        elif unit in {"千克", "公斤", "kg"}:
            total += qty * 1000.0
        elif unit in {"毫升", "ml"}:
            total += qty
        elif unit in {"个", "只"} and "蛋" in name:
            total += qty * 50.0
        elif unit in {"个", "只", "颗"}:
            total += qty * 100.0
        elif unit in {"片"}:
            total += qty * 20.0
        elif unit in {"根"}:
            total += qty * 80.0
        elif unit in {"块"}:
            total += qty * 30.0
        elif unit in {"杯", "碗"}:
            total += qty * 250.0
        elif unit in {"瓶"}:
            total += qty * 500.0
        elif unit in {"勺", "汤匙"}:
            total += qty * 15.0
        elif unit in {"小勺"}:
            total += qty * 5.0
        else:
            total += qty * 100.0
    return max(30.0, total / max(1.0, float(recipe.servings or 1)))


def parse_meal_text(message: str, *, session: Session, user: User, source: str = "voice") -> dict[str, Any] | None:
    """把「晚上吃了一个苹果和 250 毫升纯牛奶」之类拆成可入账的条目；识别不出来返回 None。"""
    text = (message or "").strip()
    if not text:
        return None
    if not any(word in text for word in ("吃了", "喝了", "吃的是", "喝的是", "吃", "喝", "记一下", "记录", "帮我记")):
        return None
    meal_type = _infer_meal_type(text)
    # 取“吃了/喝了”之后的食物描述；没有就取全句
    match = re.search(r"(?:吃了|喝了|吃的是|喝的是|吃了点|喝了点|吃|喝)(.*)$", text)
    body = match.group(1) if match and match.group(1).strip() else text
    body = re.sub(r"^(了|的|点|些|东西|饭)?", "", body.strip())
    body = body.rstrip("。！!？? ")
    if not body:
        return None
    segments = [part.strip() for part in re.split(r"和|还有|以及|、|，|,|；|;|\+", body) if part.strip()]
    if not segments:
        return None
    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == (user.id or 0))
            )
        ).all()
    )
    plans: list[dict[str, Any]] = []
    unknown: list[str] = []
    pattern = re.compile(
        r"^(?P<qty>\d+(?:\.\d+)?|[零〇一二两三四五六七八九十半]+)?\s*"
        r"(?P<unit>小勺|汤匙|毫升|ml|ML|千克|公斤|kg|KG|克|g|G|个|只|颗|杯|瓶|碗|份|片|根|块|勺)?\s*"
        r"(?P<name>.+)$"
    )
    for segment in segments:
        seg = re.sub(r"^(今天|昨天|早上|上午|中午|下午|晚上|夜宵|早餐|早饭|午餐|午饭|晚餐|晚饭|加餐|零食|我|又|还|大概|大约|左右)+", "", segment).strip()
        if not seg:
            continue
        # 优先匹配菜谱标题（如「番茄炒蛋」「燕麦牛奶杯」）
        recipe_hit = next((r for r in sorted(recipes, key=lambda x: len(x.title or ""), reverse=True) if r.title and r.title in seg), None)
        m = pattern.match(seg)
        qty_raw = m.group("qty") if m else None
        unit = (m.group("unit") if m else None) or ""
        name = _clean_food_name((m.group("name") if m else seg) or "")
        if not qty_raw:
            trailing = re.match(
                r"^(?P<name>.+?)(?P<qty>\d+(?:\.\d+)?|[零〇一二两三四五六七八九十半]+)"
                r"(?P<unit>个|只|颗|杯|瓶|碗|份|片|根|块|把|勺|小勺|汤匙)?$",
                seg,
            )
            if trailing:
                name = _clean_food_name(trailing.group("name"))
                qty_raw = trailing.group("qty")
                unit = trailing.group("unit") or unit
        qty = _cn_number(qty_raw) if qty_raw else 1.0
        if qty is None or qty <= 0 or qty > 5000:
            qty = 1.0
        if recipe_hit is not None:
            unit_l = unit.strip().lower()
            if unit_l in _WEIGHT_UNITS and qty_raw:
                grams = qty * _unit_grams(unit_l, 100.0)
                servings = grams / _recipe_grams_per_serving(recipe_hit)
            else:
                # 一个/一份/一碗 → 按份数；克/毫升绝不能当份数。
                servings = qty if qty_raw else 1.0
            if not (0.25 <= servings <= 3.0):
                unknown.append(f"{seg}（份量需在 0.25–3 份或合理克数内，请改文字确认）")
                continue
            plans.append({
                "recipe_id": recipe_hit.id,
                "dish_name": recipe_hit.title,
                "meal_type": meal_type,
                "servings": round(max(0.25, min(3.0, float(servings))), 2),
                "source": source,
            })
            continue
        food = find_food(session, name)
        if food is None and qty_raw:
            # 处理「一个苹果」这类名字前残留的量词 / 修饰
            stripped = re.sub(r"^[一二两三四五六七八九十半\d.]+(个|只|份|杯|碗|瓶|克|g)?", "", seg)
            food = find_food(session, stripped)
            if food is not None:
                name = stripped
        if food is None:
            unknown.append(seg)
            continue
        if qty_raw:
            grams = qty * _unit_grams(unit or ("个" if unit == "" else unit), float(food.serving_grams or 100))
            # 若没有单位且数字较大，按克；小数字按默认份量
            if not unit and qty_raw and qty >= 20:
                grams = qty
        else:
            grams = float(food.serving_grams or 100)
        grams = max(1.0, min(3000.0, grams))
        factor = grams / 100.0
        plans.append({
            "dish_name": food.food_name,
            "meal_type": meal_type,
            "servings": 1,
            "weight_g": round(grams, 1),
            "calories_kcal": int(round(float(food.calories_kcal or 0) * factor)),
            "protein_g": round(float(food.protein_g or 0) * factor, 1),
            "carbs_g": round(float(food.carbs_g or 0) * factor, 1),
            "fat_g": round(float(food.fat_g or 0) * factor, 1),
            "fiber_g": round(float(food.fiber_g or 0) * factor, 1),
            "added_sugar_g": round(float(food.added_sugar_g or 0) * factor, 1),
            "sodium_mg": round(float(food.sodium_mg or 0) * factor, 1),
            "gi_value": food.gi_value,
            "purine_level": food.purine_level,
            "food_groups": [food.food_group],
            "source": source,
        })
    if not plans:
        return None
    return {"meal_type": meal_type, "meal_type_label": MEAL_LABELS.get(meal_type, meal_type), "items": plans, "unknown": unknown}


def log_parse_result(*, current_user: User, session: Session, parsed: dict[str, Any]) -> dict[str, Any]:
    """用统一 log_meal 工具入账解析结果，返回汇总与回复文本。"""
    from app.services.tools import execute_tool

    logs: list[dict[str, Any]] = []
    errors: list[str] = []
    for item in parsed["items"]:
        result = execute_tool("log_meal", item, current_user=current_user, session=session)
        if isinstance(result, dict) and result.get("error"):
            errors.append(str(result["error"]))
        elif isinstance(result, dict):
            logs.append(result)
    if not logs:
        return {"matched": False, "logs": [], "errors": errors or parsed.get("unknown", []), "answer": "没有识别出可以记录的常见食物；请直接打字告诉我菜名和份量。"}
    parts = []
    for log in logs:
        macro = f"{log['dish_name']} {log['calories_kcal']} kcal/蛋白 {log['protein_g']:g} g"
        parts.append(macro)
    label = parsed["meal_type_label"]
    answer = f"已记录{label}：" + "、".join(parts) + "。"
    progress = logs[-1].get("progress") or {}
    answer += _progress_sentence(progress)
    if parsed.get("unknown"):
        answer += "没识别出、未记录：" + "、".join(parsed["unknown"]) + "，可以说得更具体或直接打字。"
    if errors:
        answer += "部分记录失败：" + "；".join(errors)
    return {"matched": True, "logs": logs, "answer": answer, "errors": errors, "unknown": parsed.get("unknown", [])}


def _progress_sentence(progress: dict[str, Any]) -> str:
    try:
        cal = progress["calories"]
        pro = progress["protein_g"]
        cal_text = f"{cal['consumed']:g}/{cal['target']:g} kcal" if cal.get("target") is not None else f"已摄入 {cal['consumed']:g} kcal"
        pro_text = f"{pro['consumed']:g}/{pro['target']:g} g" if pro.get("target") is not None else f"{pro['consumed']:g} g"
        return f"今日已摄入 {cal_text}，蛋白质 {pro_text}。"
    except (KeyError, TypeError, ValueError):
        return ""


def parse_progress_question(message: str, *, current_user: User, session: Session) -> str | None:
    """语音 / 本地规则回答「我今天蛋白质吃够了吗 / 还能吃多少」。"""
    text = message or ""
    if any(word in text for word in ("月", "周", "平均", "统计", "月报", "周报", "日均")):
        return None
    # “苹果的热量是多少”是在问食物营养，不是问今日进度。
    if not any(word in text for word in ("我", "今天", "今日", "现在", "还能", "吃够", "进度", "剩余", "已摄入", "摄入", "饿了", "超标")):
        return None
    if not any(word in text for word in ("吃够", "蛋白质", "热量", "还能吃", "今日进度", "吃多少", "今天吃了", "今天摄入", "摄入多少")):
        return None
    if "蛋白" not in text and "热量" not in text and "吃多少" not in text and "还能吃" not in text and "进度" not in text and "吃了" not in text and "摄入" not in text:
        return None
    target_date = None
    if "昨天" in text:
        from datetime import timedelta

        target_date = (datetime.now().astimezone().date() - timedelta(days=1)).isoformat()
    from app.services.tools import execute_tool

    result = execute_tool(
        "get_health_report",
        {"period": "day", **({"date": target_date} if target_date else {})},
        current_user=current_user,
        session=session,
    )
    if not isinstance(result, dict) or result.get("error"):
        return "暂时读不到今日进度，请稍后再试。"
    cal = result.get("calories", {})
    pro = result.get("protein_g", {})
    if "蛋白" in text:
        if pro.get("target") is None:
            return f"今天已经摄入蛋白质 {pro.get('consumed', 0):g} g；档案还没完善，暂时算不出目标，剩余额度也算不了。请先到「健身档案」页补全身高、体重、活动量和目标。"
        remaining = float(pro.get("remaining") or 0)
        if remaining > 0:
            return f"今天蛋白质已摄入 {pro.get('consumed', 0):g} g，目标 {pro.get('target'):g} g，剩余约 {remaining:g} g。"
        return f"今天蛋白质已摄入 {pro.get('consumed', 0):g} g，达到目标 {pro.get('target'):g} g；注意总热量也不要长期超过。"
    if "热量" in text or "还能吃" in text or "吃多少" in text:
        if cal.get("target") is None:
            return f"今天已经摄入热量 {cal.get('consumed', 0):g} kcal；请先到「健身档案」页补全身高、体重和活动量，才能算每日目标和剩余额度。我不会编一个目标给你。"
        remaining = float(cal.get("remaining") or 0)
        protein_extra = ""
        if pro.get("target") is not None:
            protein_extra = (
                f"蛋白质已摄入 {pro.get('consumed', 0):g} g，目标 {pro.get('target'):g} g，"
                f"剩余约 {pro.get('remaining', 0):g} g。"
            )
        if remaining >= 0:
            return f"今天已摄入 {cal.get('consumed', 0):g} kcal，目标 {cal.get('target'):g} kcal，剩余约 {remaining:g} kcal 的参考额度。{protein_extra}".strip()
        return f"今天已摄入 {cal.get('consumed', 0):g} kcal，超过目标 {abs(remaining):g} kcal；后面的餐次可以清淡些，但不要极端节食。"
    answer = _progress_sentence(result)
    if result.get("balance"):
        answer += result["balance"].get("message", "")
    return answer or None


def read_request_meal_type(text: str) -> str | None:
    """识别「把今天早餐读给我听」→ breakfast。"""
    if not any(word in text for word in ("读给我听", "念给我听", "朗读", "读一下")):
        return None
    for word, code in (
        ("早餐", "breakfast"), ("早饭", "breakfast"), ("午餐", "lunch"), ("午饭", "lunch"),
        ("晚餐", "dinner"), ("晚饭", "dinner"), ("加餐", "snack"), ("零食", "snack"),
        ("练后", "post_workout"), ("练前", "pre_workout"),
    ):
        if word in text:
            return code
    return None


def build_read_script(*, current_user: User, session: Session, meal_type: str) -> dict[str, Any]:
    """为「把今天的早餐读给我听」生成分条朗读脚本（优先今日餐单，其次今日记录）。"""
    from app.services.fitness_plan import FitnessPlanError, build_fitness_meal_plan

    items: list[str] = []
    source = "meal_plan"
    try:
        # 餐单只支持 breakfast/lunch/dinner/snack/pre_workout/post_workout/regular
        plan = build_fitness_meal_plan(session, current_user, scope="meal", meal_type=meal_type)
        for entry in plan.get("meals", []):
            title = entry.get("title") or "这道菜"
            kcal = entry.get("calories_kcal")
            protein = entry.get("protein_g")
            items.append(f"{title}，约 {kcal} 千卡，蛋白质 {protein} 克。".strip())
            if entry.get("reason"):
                items.append("搭配理由：" + str(entry["reason"]))
    except (FitnessPlanError, ValueError):
        source = "meal_logs"
        from app.services.diet_stats import meal_logs_for_day

        today = datetime.now().astimezone().date()
        logs = [row for row in meal_logs_for_day(session, current_user.id or 0, today) if row.meal_type == meal_type]
        for row in logs:
            items.append(f"{row.dish_name or '一餐'}，约 {row.calories_kcal} 千卡，蛋白质 {row.protein_g:g} 克。")
    label = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐", "snack": "加餐", "pre_workout": "练前餐", "post_workout": "练后餐"}.get(meal_type, meal_type)
    if not items:
        return {
            "items": [],
            "source": source,
            "title": f"今天的{label}",
            "answer": f"今天的{label}还没有可读的食谱或记录。可以先在档案完善信息后让我生成餐单，或记一餐后再来读。",
        }
    return {"items": items, "source": source, "title": f"今天的{label}"}
