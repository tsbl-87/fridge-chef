"""Agent loop + Function Calling（T-19）。"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import AsyncIterator
from datetime import date, timedelta
from functools import partial
from typing import Any

import anyio
from sqlalchemy import or_
from sqlmodel import Session, col, select

from app.config import settings
from app.models import Recipe, User
from app.services import exercise_engine, fitness_advice, tracing, turn_planner
from app.services import fitness as fitness_service
from app.services import food_data as food_data_service
from app.services import web as web_service
from app.services.ai_usage import record_ai_usage_async
from app.services.common_dishes import (
    dish_line,
    needs_diet_question,
    recommend_common_dishes,
)
from app.services.favorite_profile import build_favorite_profile
from app.services.followup import suggest_followup
from app.services.llm import (
    LLMAPIError,
    LLMClient,
    LLMError,
    LLMNotConfigured,
    chat_stream_options,
)
from app.services.meal_plan_artifact import (
    build_meal_plan_artifact,
    meal_plan_fallback_text,
)
from app.services.meal_plan_intent import detect_meal_plan_intent
from app.services.metrics import extract_usage_tokens, metrics
from app.services.prompt_registry import (
    system_prompt,
)
from app.services.recipe_engine import rating_norm, recommend_recipes
from app.services.tools import CHAT_TOOLS, execute_tool, tool_result_for_model, tool_result_to_json

MAX_TOOL_ROUNDS = 3
logger = logging.getLogger(__name__)
FITNESS_GOAL_FOLLOWUP = (
    "最后想确认一下：你已经在健身模式，想以增肌、增重、减脂、减肥还是塑形为目标？"
    "可以多选，也告诉我哪个是主目标，我再帮你把每日热量和蛋白质目标算准。"
)


def _needs_fitness_goal_followup(engine: Any, user_id: int) -> bool:
    """已切到健身模式但还没选子目标时，在正常回答最后补一句询问。"""
    with Session(engine) as db:
        user = db.get(User, user_id)
        return (
            user is not None
            and fitness_service.profile_direction(user) == "fitness"
            and not fitness_service.selected_fitness_goals(user)
        )

_WEB_TRIGGER_WORDS = (
    "联网", "搜索", "搜一下", "查一下", "查一查", "最新", "实时", "新闻",
    "价格", "多少钱", "热量", "营养",
)
_RECIPE_QUERY_WORDS = ("做法", "怎么做", "怎么烧", "怎么煮", "菜谱", "教程", "步骤", "用料")
_NUTRITION_QUERY_WORDS = (
    "热量", "卡路里", "千卡", "大卡", "营养", "能量", "蛋白质", "碳水", "脂肪", "成分",
)
_EXPLICIT_NETWORK_WORDS = (
    "联网", "搜索", "搜一下", "查一下", "查一查", "最新", "实时", "新闻", "价格", "多少钱",
)


def _local_recipe_text(recipe: Recipe) -> str:
    """用户点名的菜在本地有：直接用本地菜谱回答，不联网。"""
    ingredients = []
    for ing in recipe.ingredients or []:
        if isinstance(ing, dict):
            name = str(ing.get("name") or "")
            amount = str(ing.get("amount") or "")
            unit = str(ing.get("unit") or "")
            if name:
                ingredients.append(f"{name} {amount}{unit}".strip())
    lines = [
        f"《{recipe.title}》",
        f"约 {recipe.time_minutes} 分钟，每份约 {recipe.calories_kcal} kcal，蛋白 {recipe.protein_g:g} g。",
    ]
    if ingredients:
        lines.append("用料：" + "、".join(ingredients))
    lines.append("步骤：")
    lines.extend(f"{i}. {step}" for i, step in enumerate(recipe.steps or [], 1))
    lines.append("（营养为估算，仅供参考；食材要新鲜、彻底加热。）")
    return "\n".join(lines)


def _web_fallback_answer(message: str) -> dict[str, Any] | None:
    """本地找不到时先查公开营养数据库，仍不足以回答时再走通用网页兜底。"""
    raw = (message or "").strip()
    if not raw:
        return None
    query = raw
    for prefix in (
        "请帮我查一下", "麻烦帮我查一下", "请帮我搜一下", "帮我查一下", "帮我搜一下",
        "帮我搜索", "帮我联网", "联网查一下", "查一下", "查一查", "搜一下", "搜索", "联网",
    ):
        if query.startswith(prefix):
            query = query[len(prefix):].strip()
            break
    if not query:
        query = raw
    if any(word in query for word in _NUTRITION_QUERY_WORDS):
        try:
            found_food = food_data_service.search_food_data(query, max_results=3)
        except food_data_service.FoodDataError:
            found_food = None
        food_rows = (found_food or {}).get("results") or []
        if food_rows:
            lines = ["本地菜谱没找到，我已查公开营养数据库（USDA FoodData Central）："]
            sources = []
            for i, row in enumerate(food_rows, 1):
                lines.append(f"{i}. {row['name']}")
                if row.get("snippet"):
                    lines.append(f"   {row['snippet']}")
                lines.append(f"   来源：{row['url']}")
                sources.append({"title": row["name"], "url": row["url"]})
            lines.append("（数值为每 100g 估算，食材品种和烹饪方式不同会变化，仅供参考。）")
            return {
                "text": "\n".join(lines),
                "engine": "food_data",
                "recommendations": [],
                "sources": sources,
            }
    try:
        found = web_service.search_web(query, max_results=3)
    except web_service.WebError:
        return None
    results = found.get("results") or []
    if not results:
        return None
    lines = ["本地菜谱没找到，我已自动联网查了一下："]
    sources = []
    for i, row in enumerate(results, 1):
        lines.append(f"{i}. {row['title']}")
        if row.get("snippet"):
            lines.append(f"   {row['snippet'][:220]}")
        lines.append(f"   来源：{row['url']}")
        sources.append({"title": row["title"], "url": row["url"]})
    lines.append("（来源：Bing 实时搜索，点链接可核对完整内容。）")
    return {
        "text": "\n".join(lines),
        "engine": "web",
        "recommendations": [],
        "sources": sources,
    }


_EXERCISE_HINTS = (
    "运动", "训练", "锻炼", "练什么", "怎么练", "撸铁", "健身",
    "有氧", "力量训练", "练腿", "练胸", "练背", "练肩", "腹肌",
)
_EXERCISE_GOAL_WORDS = (
    ("增肌", "gain_muscle"),
    ("增重", "gain_weight"),
    ("减脂", "lose_fat"),
    ("减肥", "lose_weight"),
    ("塑形", "body_recomp"),
    ("保持", "maintain"),
)

_FITNESS_GOAL_CHOICE_TRIGGERS = (
    "选择健身目标",
    "选健身目标",
    "设置健身目标",
    "修改健身目标",
    "改健身目标",
    "切换健身目标",
)
_FITNESS_SUBGOAL_WORDS = (
    ("增肌", "gain_muscle"),
    ("增重", "gain_weight"),
    ("减脂", "lose_fat"),
    ("减肥", "lose_weight"),
    ("塑形", "body_recomp"),
)


def _fitness_goal_prompt(current_user: User) -> str:
    goals = fitness_service.selected_fitness_goals(current_user)
    direction = fitness_service.profile_direction(current_user)
    if direction == "medical":
        current = "现在是医疗健康模式，只做饮食和健康信息参考，不能替代医生"
    elif goals:
        current = (
            "现在选的是健身：" + "、".join(fitness_service.GOAL_LABELS[g] for g in goals)
            + "；主目标 " + fitness_service.GOAL_LABELS.get(current_user.goal or "maintain", "保持")
        )
    elif direction == "fitness":
        current = "现在是健身模式，还没选具体健身目标。"
    else:
        current = "现在是爱吃模式，优先推荐你爱吃的菜，热量按保持算"
    return "\n".join([
        "你想选哪个方向？",
        "1. 健身：增肌、增重、减脂、减肥、塑形，可以多选。",
        "2. 爱吃：不设健身目标，优先推荐你爱吃的菜，同时注意营养均衡。",
        "3. 医疗健康：做饮食与健康信息参考，不诊断、不开药，不能替代医生。",
        current + "。",
        "直接回复就行，例如「增肌、塑形，主目标增肌」「爱吃」或「医疗健康」。",
    ])


def _goal_choice_answer(
    current_user: User,
    session: Session,
    goals: list[str],
    primary: str | None,
    *,
    direction: str,
) -> dict[str, Any]:
    try:
        targets = fitness_service.apply_profile_direction(
            current_user,
            direction,
            fitness_goals=goals if direction == "fitness" else None,
            primary_goal=primary if direction == "fitness" else None,
        )
    except ValueError as exc:
        return {"text": str(exc), "engine": "rule", "recommendations": []}
    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    if direction == "fitness":
        names = "、".join(fitness_service.GOAL_LABELS[g] for g in goals)
        primary_label = fitness_service.GOAL_LABELS.get(primary or current_user.goal or "maintain", "保持")
        lines = [f"已保存健身目标：{names}。主目标：{primary_label}。"]
    elif direction == "medical":
        lines = [
            "已切换到医疗健康模式。这里只做饮食和健康信息参考，不诊断、不开药，也不能替代医生。",
            "如果出现胸痛、呼吸困难、意识不清等急症，请立即就医或拨打急救电话。",
        ]
    else:
        lines = ["已切换到爱吃模式：不设健身子目标，优先推荐你爱吃的菜，热量按保持（TDEE）计算。"]
    if targets is not None:
        if direction == "medical":
            lines.append(
                f"日常热量先按维持估算：{targets['calorie_target_kcal']} kcal，蛋白质 {targets['protein_target_g']} g。"
                "具体饮食安排请听医生或注册营养师的建议。"
            )
        else:
            lines.append(
                f"每日热量目标 {targets['calorie_target_kcal']} kcal，蛋白质 {targets['protein_target_g']} g。"
            )
        lines.append("补充：饮食数字只是估算，仅供参考，不构成医疗建议。")
    else:
        lines.append("身体数据还没填全，暂时算不出热量。先去「健身档案」页补全身高、体重和活动量。")
    return {"text": "\n".join(lines), "engine": "rule", "recommendations": []}


def _fitness_goal_selection_fallback(
    message: str,
    *,
    current_user: User,
    session: Session,
) -> dict[str, Any] | None:
    """在聊天里切换健身 / 爱吃 / 医疗健康方向，支持多选健身目标与主目标。"""
    goal_hits = [
        (message.find(word), code)
        for word, code in _FITNESS_SUBGOAL_WORDS
        if word in message
    ]
    goal_hits.sort()
    goals = [code for _, code in goal_hits]
    trigger = next((word for word in _FITNESS_GOAL_CHOICE_TRIGGERS if word in message), None)
    choose_word = any(
        word in message
        for word in ("选择", "选", "设置", "改成", "改为", "设为", "切换", "主目标")
    )
    has_exercise = any(word in message for word in _EXERCISE_HINTS)
    cleaned = message.strip(" \t\r\n。！!.")
    is_health_choice = (
        "健康饮食" in message or "普通" in message or "爱吃" in message
    ) and (
        cleaned in ("健康饮食", "健康饮食模式", "普通", "普通模式", "爱吃", "爱吃模式")
        or any(word in message for word in ("选", "改", "切换", "换", "设置", "我要"))
    )
    is_medical_choice = "医疗" in message and (
        cleaned in ("医疗", "医疗健康", "医疗模式", "医疗健康模式")
        or any(word in message for word in ("选", "切换", "改", "换", "设置", "我要"))
    )
    if is_medical_choice:
        return _goal_choice_answer(current_user, session, [], "maintain", direction="medical")
    if is_health_choice and not goals:
        return _goal_choice_answer(current_user, session, [], "maintain", direction="healthy")
    if trigger and not goals:
        return {"text": _fitness_goal_prompt(current_user), "engine": "rule", "recommendations": []}
    if not goals:
        return None
    if not ("主目标" in message or choose_word or (len(goals) >= 2 and not has_exercise)):
        return None
    primary = None
    match = re.search(r"主目标\s*[是为：: ]*\s*(增肌|增重|减脂|减肥|塑形)", message)
    if match:
        primary = next(code for word, code in _FITNESS_SUBGOAL_WORDS if word == match.group(1))
    elif goals:
        primary = goals[0]
    return _goal_choice_answer(current_user, session, goals, primary, direction="fitness")


def _exercise_scene_from_message(message: str) -> str | None:
    text = (message or "").lower()
    if "居家" in text or "在家" in text or "home" in text:
        return "home"
    if "健身房" in text or "gym" in text:
        return "gym"
    return None


def _exercise_plan_lines(plan: dict[str, Any]) -> list[str]:
    lines = ["【" + plan["scene_label"] + "】约 " + str(plan["total_minutes"]) + " 分钟"]
    exercises = plan.get("exercises") or plan.get("workout") or []
    if not exercises:
        lines.append("按这个时间和水平，这个场景暂时没排到合适的动作。")
        return lines
    for i, ex in enumerate(exercises, 1):
        kcal = round(int(ex.get("minutes") or 0) * float(ex.get("calories_per_minute") or 0))
        lines.append(
            f"{i}. {ex['name']}：{ex['sets']} 组 × {ex['reps']}，组间休息 {ex['rest_seconds']} 秒"
            f"（约 {ex['minutes']} 分钟，约 {kcal} kcal）"
        )
    return lines


def _exercise_fallback(
    message: str,
    current_user: User,
    session: Session | None = None,
) -> dict[str, Any] | None:
    """用户问训练 / 运动时，没有大模型也按目标和已记住的场景给动作。"""
    if not any(word in message for word in _EXERCISE_HINTS):
        return None
    if any(word in message for word in ("吃", "餐", "菜谱", "食谱", "做饭", "食材")):
        return None

    chosen_scene = _exercise_scene_from_message(message)
    if chosen_scene is not None and session is not None:
        current_user.fitness_scene = chosen_scene
        session.add(current_user)
        session.commit()
        session.refresh(current_user)

    goal = next((code for word, code in _EXERCISE_GOAL_WORDS if word in message), None)
    goal = goal or current_user.goal
    if not goal or goal not in exercise_engine.GOAL_LABELS:
        return {
            "text": (
                "你的健身目标是什么？告诉我「增肌」「减脂」「塑形」「增重」「减肥」或「保持」，"
                "我马上给你排今天练什么。"
            ),
            "engine": "rule",
            "recommendations": [],
        }
    time_match = re.search(r"(\d{1,3})\s*分钟", message)
    max_time = int(time_match.group(1)) if time_match else None
    if max_time is not None and not (5 <= max_time <= 180):
        max_time = None
    level = "beginner" if any(word in message for word in ("新手", "入门", "刚开始")) else None
    scene = current_user.fitness_scene

    if any(word in message for word in ("建议", "每天", "每日", "今日")):
        day_plan = fitness_advice.build_daily_advice(
            goal,
            level=level,
            max_time_minutes=max_time,
            scene=scene,
        )
        day_lines = [
            f"今日健身建议 · {day_plan['date']} {day_plan['weekday']} · {day_plan['goal_label']}",
        ]
        if scene is None:
            day_lines.append("你还没有记录健身场景，下面两套方案都给你。")
        else:
            day_lines.append("已记住你的健身场景：" + day_plan["scene_label"] + "。")
        for item in day_plan["plans"]:
            day_lines.append("")
            day_lines.append(f"【{item['scene_label']}】{item['focus']}（共约 {item['total_minutes']} 分钟）")
            for i, ex in enumerate(item["workout"], 1):
                day_lines.append(
                    f"{i}. {ex['name']}：{ex['sets']} 组 × {ex['reps']}，组间休息 {ex['rest_seconds']} 秒"
                )
        day_lines.extend([
            "",
            "训练：" + day_plan["advice"]["training"],
            "营养：" + day_plan["advice"]["nutrition"],
            "恢复：" + day_plan["advice"]["recovery"],
            day_plan["disclaimer"],
            "",
            day_plan["scene_prompt"],
        ])
        return {"text": "\n".join(day_lines), "engine": "rule", "recommendations": []}

    plan = exercise_engine.recommend_scene_plans(
        exercise_engine.load_exercises(),
        goal,
        scene=scene,
        level=level,
        max_time_minutes=max_time,
        limit=5,
    )
    if scene is None:
        lines = [f"按你的目标「{plan['goal_label']}」，你还没有记录健身场景，下面两套方案都给你："]
    else:
        lines = [f"按你的目标「{plan['goal_label']}」，已记住你的健身场景「{plan['scene_label']}」，今天练这些："]
    for item in plan["plans"]:
        lines.append("")
        lines.extend(_exercise_plan_lines(item))
    lines.append("")
    lines.append("每周建议：" + plan["weekly_tip"])
    lines.append(plan["disclaimer"])
    lines.append("")
    lines.append(plan["scene_prompt"])
    return {"text": "\n".join(lines), "engine": "rule", "recommendations": []}


_PROGRESS_HINTS = (
    "还能吃多少", "还可以吃多少", "还能吃多少热量", "今日进度", "今天进度",
    "已摄入", "摄入多少", "今天吃了多少", "剩余热量", "还剩多少热量", "热量还剩",
)


def _progress_text(progress: dict[str, Any]) -> str:
    calories = progress["calories"]
    protein = progress["protein_g"]
    if calories.get("target") is None:
        return (
            f"今天已摄入 {calories['consumed']:g} kcal、蛋白质 {protein['consumed']:g} g。"
            "你的健身档案还没填完整，算不出每日目标；先到「健身档案」页补全身高、"
            "体重和活动量，我不会编一个目标数给你。"
        )
    return (
        f"今天已摄入 {calories['consumed']:g} / {calories['target']:g} kcal，"
        f"剩余 {calories['remaining']:g} kcal；蛋白质 {protein['consumed']:g} / "
        f"{protein['target']:g} g，剩余 {protein['remaining']:g} g。"
        f"今天共 {progress['meal_count']} 条饮食记录。营养为估算，仅供参考。"
    )


def _tracking_fallback(
    message: str, *, current_user: User, session: Session
) -> dict[str, Any] | None:
    """没有大模型时也能查今日进度、记体重和记一餐（只处理明确的短句）。"""
    if any(word in message for word in _PROGRESS_HINTS):
        args: dict[str, Any] = {}
        if "昨天" in message:
            args["date"] = (date.today() - timedelta(days=1)).isoformat()
        result = execute_tool(
            "get_health_report",
            {"period": "day", **args},
            current_user=current_user,
            session=session,
        )
        if "error" in result:
            return {"text": str(result["error"]), "engine": "rule", "recommendations": []}
        return {"text": _progress_text(result), "engine": "rule", "recommendations": []}

    if "体重" in message and "目标体重" not in message:
        match = re.search(r"(\d{2,3}(?:\.\d+)?)\s*(kg|KG|公斤|千克|斤)", message)
        if match:
            weight = float(match.group(1))
            if match.group(2) == "斤":
                weight /= 2
            result = execute_tool(
                "log_weight",
                {"weight_kg": weight},
                current_user=current_user,
                session=session,
            )
            if "error" in result:
                return {"text": str(result["error"]), "engine": "rule", "recommendations": []}
            text = f"已记录体重 {result['weight_kg']:g} kg。"
            if result.get("change_kg") is not None:
                change = result["change_kg"]
                if change < 0:
                    text += f"比上次下降 {abs(change):g} kg。"
                elif change > 0:
                    text += f"比上次上升 {change:g} kg。"
                else:
                    text += "和上次一样。"
            if result.get("distance_to_target_kg") is not None:
                text += (
                    f"距目标体重 {result['target_weight_kg']:g} kg 还有 "
                    f"{result['distance_to_target_kg']:g} kg。"
                )
            return {"text": text, "engine": "rule", "recommendations": []}

    has_record_word = any(word in message for word in ("记一下", "记录", "帮我记", "记一餐", "记个", "记下"))
    meal_words = (
        ("早餐", "breakfast"), ("早饭", "breakfast"),
        ("午餐", "lunch"), ("午饭", "lunch"), ("中午", "lunch"),
        ("晚餐", "dinner"), ("晚饭", "dinner"), ("晚上", "dinner"),
        ("加餐", "snack"), ("零食", "snack"),
    )
    meal_type = next((code for word, code in meal_words if word in message), None)
    if (has_record_word or (meal_type is not None and "吃了" in message)):
        recipes = list(
            session.exec(
                select(Recipe).where(
                    or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id)
                )
            ).all()
        )
        hit = next((r for r in sorted(recipes, key=lambda x: len(x.title or ""), reverse=True)
                    if r.title and r.title in message), None)
        if hit is not None:
            if meal_type is None:
                return {
                    "text": "这顿是早餐、午餐、晚餐还是加餐？告诉我餐次我再记。",
                    "engine": "rule", "recommendations": [],
                }
            servings_match = re.search(r"(\d+(?:\.\d+)?)\s*份", message)
            servings = float(servings_match.group(1)) if servings_match else 1
            result = execute_tool(
                "log_meal",
                {"recipe_id": hit.id, "meal_type": meal_type, "servings": servings},
                current_user=current_user,
                session=session,
            )
            if "error" in result:
                return {"text": str(result["error"]), "engine": "rule", "recommendations": []}
            label = next(word for word, code in meal_words if code == meal_type and word != "中午")
            text = (
                f"已记录{label}：{result['dish_name']}（{result['servings']:g} 份），"
                f"热量 {result['calories_kcal']} kcal、蛋白质 {result['protein_g']:g} g。"
            )
            return {
                "text": text + _progress_text(result["progress"]),
                "engine": "rule",
                "recommendations": [{"id": hit.id, "title": hit.title}],
            }
    return None


def _sdd_fallback(
    message: str,
    *,
    current_user: User,
    session: Session,
    allow_remote: bool = True,
) -> dict[str, Any] | None:
    """SDD V1.0 新功能在无大模型时也能用的本地意图：统计、营养查询、慢病、运动、口述记餐。"""
    from app.services import voice_commands
    from app.services.medical_rules import normalize_chronic_tags

    text = (message or "").strip()
    if not text:
        return None
    answer = voice_commands.parse_progress_question(text, current_user=current_user, session=session)
    if answer:
        return {"text": answer, "engine": "rule", "recommendations": []}

    # 口述 / 打字「晚上吃了一个苹果和 250 毫升纯牛奶」：本地食物库解析后直接记账。
    if any(word in text for word in ("吃了", "喝了")) and not any(word in text for word in ("怎么做", "做法", "多少", "热量", "能做什么", "能用")):
        parsed = voice_commands.parse_meal_text(text, session=session, user=current_user, source="manual")
        if parsed is not None:
            result = voice_commands.log_parse_result(current_user=current_user, session=session, parsed=parsed)
            if result.get("matched"):
                return {"text": result["answer"], "engine": "rule", "recommendations": [], "meal_logs": result.get("logs", [])}

    # 自然语言月度统计（"我上个月平均每天吃多少蛋白质"）
    if "月" in text and any(word in text for word in ("平均", "统计", "月报", "日均", "每天", "吃了多少", "蛋白质", "热量", "怎么样")):
        month = None
        match = re.search(r"(\d{4})\s*[-年]\s*(\d{1,2})", text)
        if match:
            month = f"{int(match.group(1)):04d}-{int(match.group(2)):02d}"
        elif "上个月" in text or "上月" in text:
            previous_day = date.today().replace(day=1) - timedelta(days=1)
            month = f"{previous_day.year:04d}-{previous_day.month:02d}"
        result = execute_tool(
            "get_health_report",
            {"period": "month", **({"month": month} if month else {})},
            current_user=current_user,
            session=session,
        )
        if isinstance(result, dict) and not result.get("error"):
            avg = result["daily_average"]
            due = result["recorded_days"]
            if "蛋白" in text:
                head = f"{result['month']} 日均蛋白质 {avg['protein_g']} g（有记录的 {due} 天平均；每日目标 {result['targets'].get('protein_target_g')} g）。"
            elif "热量" in text:
                head = f"{result['month']} 日均热量 {avg['calories_kcal']} kcal（有记录的 {due} 天平均；每日目标 {result['targets'].get('calorie_target_kcal')} kcal）。"
            else:
                head = (
                    f"{result['month']} 日均：热量 {avg['calories_kcal']} kcal、蛋白质 {avg['protein_g']} g、"
                    f"碳水 {avg['carbs_g']} g、脂肪 {avg['fat_g']} g；本月记录 {due} 天。"
                )
            tail = result.get("suggestion") or " ".join(result.get("suggestions") or [])
            return {"text": head + (tail if tail else ""), "engine": "rule", "recommendations": []}

    if any(word in text for word in ("这周", "本周", "最近7天", "最近七天", "周报", "这一周")):
        result = execute_tool(
            "get_health_report",
            {"period": "week"},
            current_user=current_user,
            session=session,
        )
        if isinstance(result, dict) and not result.get("error"):
            meals = result.get("meals", {})
            lines = [
                f"最近 7 天（{result['start_date']} 至 {result['end_date']}）记录了 {result['recorded_days']} 天："
                f"日均热量 {meals.get('avg_calories_kcal', 0)} kcal、蛋白质 {meals.get('avg_protein_g', 0)} g、"
                f"碳水 {meals.get('avg_carbs_g', 0)} g、脂肪 {meals.get('avg_fat_g', 0)} g。",
            ]
            if result.get("suggestion"):
                lines.append(result["suggestion"])
            return {"text": "\n".join(lines), "engine": "rule", "recommendations": []}

    # 营养数值查询：先走本地食物营养库，不编造。
    grams_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:克|g|G)\s*([^\s，。？?]+)", text)
    if grams_match and any(word in text for word in ("多少", "热量", "蛋白", "碳水", "脂肪", "营养", "GI", "gi", "嘌呤", "钠")):
        name = re.sub(r"(的|里|中|有多少|多少)$", "", grams_match.group(2))
        if allow_remote:
            result = execute_tool(
                "lookup_nutrition",
                {"query": name, "weight_g": float(grams_match.group(1))},
                current_user=current_user,
                session=session,
            )
        else:
            from app.services.tools import ToolError, _query_nutrition

            try:
                result = _query_nutrition(
                    current_user=current_user,
                    session=session,
                    food_name=name,
                    weight_g=float(grams_match.group(1)),
                )
            except ToolError as exc:
                result = {"error": str(exc)}
        if isinstance(result, dict) and result.get("found"):
            n = result["nutrition"]
            return {
                "text": (
                    f"{grams_match.group(1)} g {result['food_name']}：热量 {n['calories_kcal']} kcal、蛋白质 {n['protein_g']} g、"
                    f"碳水 {n['carbs_g']} g、脂肪 {n['fat_g']} g；GI {result['per_100g']['gi_value']}，"
                    f"嘌呤 {result['per_100g']['purine_level_label']}。数值来自本地食物营养库（已匹配条目来自 USDA FoodData Central，未匹配条目为本地估算，来源见来源字段），仅供参考。"
                ),
                "engine": "rule", "recommendations": [],
            }
        if isinstance(result, dict) and result.get("error"):
            return {
                "text": str(result["error"]),
                "engine": "rule",
                "recommendations": [],
            }
        if isinstance(result, dict) and not result.get("found"):
            return {"text": result.get("message", "本地营养库没有找到这个食物。"), "engine": "rule", "recommendations": []}

    # 慢病标签设置 / 查询 / 周度复盘
    detected: list[str] = []
    for word, code in (("2型糖尿病", "type2_diabetes"), ("糖尿病", "type2_diabetes"), ("高血压", "hypertension"), ("痛风", "gout"), ("高血脂", "hyperlipidemia"), ("高脂血症", "hyperlipidemia")):
        if word in text and code not in detected:
            detected.append(code)
    if detected and any(word in text for word in ("我有", "慢病标签", "设置", "标记", "勾选", "我的慢病")):
        try:
            tags = normalize_chronic_tags(detected)
        except ValueError:
            tags = detected
        result = execute_tool(
            "health_rules",
            {"action": "set_tags", "tags": tags},
            current_user=current_user,
            session=session,
        )
        if isinstance(result, dict) and not result.get("error"):
            limits = result.get("limits", {})
            parts = [f"已设置慢病标签：{'、'.join(result.get('labels') or [])}。"]
            if limits.get("added_sugar_g"):
                parts.append(f"添加糖上限约 {limits['added_sugar_g']:g} g/天。")
            if limits.get("sodium_mg"):
                parts.append(f"钠上限约 {limits['sodium_mg']:g} mg/天。")
            if limits.get("purine_mg"):
                parts.append(f"嘌呤上限约 {limits['purine_mg']:g} mg/天（估算）。")
            if limits.get("fat_g"):
                parts.append(f"脂肪参考上限约 {limits['fat_g']:g} g/天。")
            parts.append("这些是通用饮食参考，不替代医生。")
            return {"text": "".join(parts), "engine": "rule", "recommendations": []}

    if any(word in text for word in ("风险复盘", "有没有超标", "超标天数", "周度风险", "控糖复盘", "控盐复盘")):
        result = execute_tool(
            "health_rules",
            {"action": "risk"},
            current_user=current_user,
            session=session,
        )
        if isinstance(result, dict) and not result.get("error"):
            exceeded = result.get("exceeded_days", {})
            if not result.get("enabled"):
                return {"text": "你还没有设置慢病标签；先在档案里勾选，再来看周度风险复盘。", "engine": "rule", "recommendations": []}
            names = {"added_sugar_g": "添加糖", "sodium_mg": "钠", "purine_mg": "嘌呤", "fat_g": "脂肪"}
            detail = "、".join(f"{names[key]}超限 {count} 天" for key, count in exceeded.items() if count) or "本周没有超限"
            return {"text": f"最近 7 天慢病风险复盘：{detail}。" + " ".join(result.get("advice", [])[:3]), "engine": "rule", "recommendations": []}

    if any(word in text for word in ("红黑榜", "能吃什么", "不能吃什么", "饮食原则", "怎么吃")) and (detected or any(word in text for word in ("糖尿病", "高血压", "痛风", "高血脂", "控糖", "控盐", "控脂", "降压"))):
        result = execute_tool(
            "health_rules",
            {"action": "rules"},
            current_user=current_user,
            session=session,
        )
        if isinstance(result, dict) and not result.get("error"):
            if not result.get("chronic_tags"):
                return {"text": "你还没有设置慢病标签；先在档案里勾选（或对我说“我有高血压 / 痛风 / 糖尿病”），我再给对应的红黑榜与上限。", "engine": "rule", "recommendations": []}
            return {"text": "；".join(result.get("meal_order_advice", [])[:3]) + " 红黑榜可在「健康规则」里查看；仅作饮食参考。", "engine": "rule", "recommendations": []}

    # 运动消耗记录
    if any(word in text for word in ("跑步", "快走", "慢跑", "游泳", "骑行", "跳绳", "力量训练", "健身", "瑜伽", "散步")) and any(word in text for word in ("分钟", "消耗", "千卡", "kcal")) and any(word in text for word in ("记", "打卡", "跑了", "走了", "练了", "消耗")):
        name = next(word for word in ("力量训练", "跑步", "快走", "慢跑", "游泳", "骑行", "跳绳", "健身", "瑜伽", "散步") if word in text)
        duration_match = re.search(r"(\d+(?:\.\d+)?)\s*分钟", text)
        kcal_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:千卡|大卡|kcal|KCAL)", text)
        args: dict[str, Any] = {"exercise_name": name}
        if duration_match:
            args["duration_minutes"] = float(duration_match.group(1))
        if kcal_match:
            args["calories_burned"] = float(kcal_match.group(1))
        if not duration_match and not kcal_match:
            return None
        result = execute_tool("log_exercise", args, current_user=current_user, session=session)
        if isinstance(result, dict) and not result.get("error"):
            return {"text": f"已记录{name}：" + str(result.get("message", "")), "engine": "rule", "recommendations": []}

    if any(word in text for word in ("训练日", "休息日")) and any(word in text for word in ("多少", "目标", "热量", "蛋白", "吃多少")):
        day_type = "training" if "训练日" in text else "rest"
        result = execute_tool("get_day_targets", {"day_type": day_type}, current_user=current_user, session=session)
        if isinstance(result, dict) and not result.get("error"):
            t = result["targets"]
            return {
                "text": (
                    f"{result['day_type_label']}参考：{t['calorie_target_kcal']} kcal，蛋白质 {t['protein_target_g']} g，"
                    f"碳水 {t.get('carbs_target_g')} g，脂肪 {t.get('fat_target_g')} g。训练日含练后加餐安排；仅为估算。"
                ),
                "engine": "rule", "recommendations": [],
            }
    return None


_BALANCE_VEG_WORDS = (
    "菠菜", "生菜", "西兰花", "黄瓜", "茄子", "番茄", "西红柿", "冬瓜", "木耳",
    "包菜", "香菇", "土豆", "玉米", "胡萝卜", "青菜", "韭菜", "豆腐", "蔬菜",
)


def _meal_balance(recipe: Recipe) -> int:
    """0~2：有蛋白、有蔬菜各记一分，用来在「大众菜」排序里偏向均衡的搭配。"""
    names = " ".join(
        str(item.get("name") or "")
        for item in (recipe.ingredients or [])
        if isinstance(item, dict)
    )
    text = f"{recipe.title or ''} {names}"
    return int((recipe.protein_g or 0) >= 12) + int(
        any(word in text for word in _BALANCE_VEG_WORDS)
    )


def _common_dish_text(
    current_user: User,
    session: Session,
    message: str,
    *,
    prefix: str,
) -> str:
    """菜谱库为空时的常见菜推荐：给具体中文菜名，而不是只说「不能编造」。"""
    profile = build_favorite_profile(session, current_user.id or 0)
    dishes = recommend_common_dishes(
        current_user, limit=3, query=message, profile=profile
    )
    if not dishes:
        return prefix + "先按有蛋白、有蔬菜、主食不省的方向吃；营养为估算，仅供参考。"
    lines = [prefix]
    lines.extend(dish_line(index, dish) for index, dish in enumerate(dishes, 1))
    lines.append("营养是每份估算，仅供参考。")
    if needs_diet_question(current_user):
        lines.append(
            "另外问一下：你有没有忌口或过敏？告诉我一声（比如「不吃香菜」「对虾过敏」），"
            "我记进档案，之后的推荐都会避开。"
        )
    return "\n".join(lines)


def fallback_chat(
    message: str,
    *,
    current_user: User,
    session: Session,
    allow_web: bool = True,
    local_only: bool = False,
) -> dict[str, Any]:
    """大模型不可用时的兜底：本地优先；找不到就自动联网，不提示用户自己去搜。"""
    message = (message or "").strip()
    from app.services.health_diet import screen_health_question

    screening = screen_health_question(message)
    if screening.get("blocked"):
        return {"text": str(screening["message"]), "engine": "rule", "recommendations": []}
    goal_answer = _fitness_goal_selection_fallback(
        message, current_user=current_user, session=session
    )
    if goal_answer is not None:
        return goal_answer
    sdd_answer = _sdd_fallback(
        message,
        current_user=current_user,
        session=session,
        allow_remote=allow_web and not local_only,
    )
    if sdd_answer is not None:
        return sdd_answer
    exercise_answer = _exercise_fallback(message, current_user, session)
    if exercise_answer is not None:
        return exercise_answer
    tracking_answer = _tracking_fallback(
        message, current_user=current_user, session=session
    )
    if tracking_answer is not None:
        return tracking_answer
    message_goal = next((code for word, code in _EXERCISE_GOAL_WORDS if word in message), None)
    if (
        (message_goal is not None or "健身餐" in message)
        and fitness_service.targets_for_user(current_user) is None
    ):
        return {
            "text": (
                "你的健身档案还没填完整，算不出热量和蛋白质目标。"
                "先到「健身档案」页补全身高、体重和活动量（也要选目标），"
                "我再按这些数字推荐；现在不会编一个目标给你。"
            ),
            "engine": "rule",
            "recommendations": [],
        }
    if allow_web and any(word in message for word in _WEB_TRIGGER_WORDS):
        web_answer = _web_fallback_answer(message)
        if web_answer is not None:
            return web_answer
    if (
        local_only
        and not allow_web
        and any(word in message for word in _EXPLICIT_NETWORK_WORDS)
    ):
        return {
            "text": (
                "当前是本地快速回答，不调用云端模型、不联网搜索。"
                "这个问题需要联网查询，我无法在本地确认；可以改用本地已有的菜谱、营养库或你的记录来问。"
            ),
            "engine": "local",
            "recommendations": [],
            "local_intent": "network_unavailable",
        }

    recipes = list(
        session.exec(
            select(Recipe).where(
                or_(col(Recipe.owner_id).is_(None), col(Recipe.owner_id) == current_user.id)
            )
        ).all()
    )

    # 用户点名的菜在本地有：直接给本地做法。
    local_hit = next(
        (r for r in sorted(recipes, key=lambda x: len(x.title or ""), reverse=True)
         if r.title and r.title in message),
        None,
    )
    if local_hit is not None:
        return {
            "text": _local_recipe_text(local_hit),
            "engine": "rule",
            "recommendations": [{"id": local_hit.id, "title": local_hit.title}],
            "local_intent": "recipe",
        }

    # 点名了本地没有的菜 / 问做法：不用等用户说「联网」，直接自动搜。
    if any(word in message for word in _RECIPE_QUERY_WORDS):
        if allow_web:
            web_answer = _web_fallback_answer(message)
            if web_answer is not None:
                return web_answer
        elif local_only:
            return {
                "text": (
                    "你的本地菜谱里没有这道菜。当前是本地快速回答，不联网，我不会编造做法。"
                    "可以把它保存到「我的菜谱」后再问我。"
                ),
                "engine": "local",
                "recommendations": [],
                "local_intent": "recipe_missing",
            }

    all_names: list[str] = []
    for r in recipes:
        for ing in r.ingredients or []:
            if isinstance(ing, dict) and ing.get("name"):
                all_names.append(str(ing["name"]))
    mentioned = list(dict.fromkeys(n for n in all_names if n and n in (message or "")))

    from app.services.nutrition_context import build_nutrition_context

    diet_context = build_nutrition_context(current_user)
    favorite_profile = build_favorite_profile(session, current_user.id or 0)
    rows = recommend_recipes(
        recipes,
        mentioned,
        limit=3,
        goal=message_goal or current_user.goal,
        extra_ingredients=mentioned,
        taste_prefs=current_user.taste_prefs or [],
        exclude_allergens=current_user.allergens or [],
        exclude_ingredient_terms=diet_context.avoid_terms,
        favorite_recipe_ids=favorite_profile.get("favorite_ids") or None,
        favorite_profile=favorite_profile,
        prefer_high_quality_protein=bool(
            getattr(current_user, "prefer_high_quality_protein", True)
        ),
    )
    if not rows:
        if allow_web:
            web_answer = _web_fallback_answer(message)
            if web_answer is not None:
                return web_answer
        if local_only:
            return {
                "text": _common_dish_text(
                    current_user, session, message,
                    prefix="你的菜谱库里还没有菜，先按常见的家常菜给你挑几道：",
                ),
                "engine": "local",
                "recommendations": [],
                "local_intent": "recipe_empty",
            }
        text = _common_dish_text(
            current_user, session, message,
            prefix="AI 服务暂时不可用，已用本地规则。你的菜谱库里还没有菜，先按常见的家常菜给你挑几道：",
        )
        return {"text": text, "engine": "rule", "recommendations": []}

    if not (
        favorite_profile.get("favorite_count")
        or current_user.taste_prefs
        or message_goal
        or current_user.goal
        or mentioned
    ):
        # 没有任何个人偏好时，按大众爱吃的排序，并把有蛋白有蔬菜的搭配往前放。
        rows.sort(
            key=lambda row: -(
                rating_norm(row["recipe"]) + 0.08 * _meal_balance(row["recipe"])
            )
        )

    lines = [
        "按你的档案和现有菜谱，我筛了这几道（本地规则，营养为估算）："
        if local_only
        else "AI 服务暂时不可用，已用本地规则给你推荐："
    ]
    recs = []
    for i, row in enumerate(rows, 1):
        r = row["recipe"]
        miss = "、".join(row["missing_ingredients"]) or "无"
        badge = f"【{row['protein_badge']}】" if row.get("protein_badge") else ""
        lines.append(
            f"{i}. {badge}{r.title}（{r.time_minutes} 分钟，{r.calories_kcal} kcal，"
            f"蛋白 {r.protein_g:g} g；缺：{miss}）"
        )
        recs.append({
            "id": r.id, "title": r.title, "time_minutes": r.time_minutes,
            "calories_kcal": r.calories_kcal, "protein_g": r.protein_g,
            "match_score": row["match_score"],
            "protein_badge": row.get("protein_badge") or "",
            "missing_ingredients": row["missing_ingredients"],
        })
    if len(rows) < 3:
        # 菜谱库里的菜不够三道时，补几道常见菜品，而不是让用户只能在这几道里选。
        owned = {row["recipe"].title for row in rows}
        extra_dishes = [
            dish for dish in recommend_common_dishes(
                current_user,
                limit=3 - len(rows),
                query=message,
                profile=favorite_profile,
            )
            if dish["title"] not in owned
        ]
        if extra_dishes:
            lines.append("菜谱库里就这几道，再从常见做法里补几道：")
            lines.extend(
                dish_line(index, dish)
                for index, dish in enumerate(extra_dishes, len(rows) + 1)
            )
    lines.append("（以上为本地规则推荐，营养为估算。）")
    return {
        "text": "\n".join(lines),
        "engine": "local" if local_only else "rule",
        "recommendations": recs,
        "local_intent": "recipe_recommendation" if local_only else "recipe",
    }


def _tool_call_payload(call: Any) -> dict[str, Any]:
    return {
        "id": call.id,
        "type": "function",
        "function": {"name": call.name, "arguments": call.arguments or "{}"},
    }


def _execute_tool_isolated(
    engine: Any, user_id: int, name: str, arguments: Any
) -> Any:
    """在 worker 线程内新建 Session，避免把请求线程的 Session 跨线程使用。"""
    with Session(engine) as worker_session:
        worker_user = worker_session.get(User, user_id)
        if worker_user is None:
            return {"error": "用户不存在"}
        return execute_tool(
            name, arguments, current_user=worker_user, session=worker_session
        )


def _fallback_chat_isolated(engine: Any, user_id: int, message: str) -> dict[str, Any]:
    with Session(engine) as worker_session:
        worker_user = worker_session.get(User, user_id)
        if worker_user is None:
            return {"text": "账号不存在。", "engine": "rule", "recommendations": []}
        return fallback_chat(
            message, current_user=worker_user, session=worker_session
        )


def _local_chat_isolated(
    engine: Any, user_id: int, message: str, local_only: bool
) -> dict[str, Any]:
    with Session(engine) as worker_session:
        worker_user = worker_session.get(User, user_id)
        if worker_user is None:
            return {
                "handled": True,
                "text": "账号不存在。",
                "engine": "local",
                "intent": "account_missing",
                "recommendations": [],
                "meal_plan": None,
            }
        from app.services.local_chat import local_chat_answer

        return local_chat_answer(
            message,
            current_user=worker_user,
            session=worker_session,
            local_only=local_only,
        )


async def run_agent(
    message: str,
    *,
    current_user: User,
    session: Session,
    history: list[dict[str, Any]] | None = None,
    client: LLMClient | None = None,
    memory_block: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """一次对话：流式文本 → 执行工具（≤3 轮）→ 强制收尾回答。产出 dict 事件。

    事件：{"type": "text", "text": ...}
          {"type": "tool_call", "id", "name", "arguments", "result"}
          {"type": "done", "finish_reason", "engine"?}
    """
    from app.services.health_diet import guard_health_output, screen_health_question

    screening = screen_health_question(message)
    if screening.get("blocked"):
        # 医疗安全红线在调用模型前原样拦截：不把用药 / 诊断问题交给模型自由发挥。
        yield {"type": "text", "text": str(screening["message"])}
        yield {"type": "done", "finish_reason": "stop", "engine": "rule"}
        return
    # 用户说「对虾过敏」「我不吃香菜」时先写进档案，本条回答就能按新忌口推荐。
    from app.services.diet_profile import apply_diet_mentions

    try:
        diet_notice = apply_diet_mentions(session, current_user, message)
    except Exception:  # noqa: BLE001 - 档案写入失败不能挡住这次回答
        logger.exception("diet profile update failed")
        diet_notice = ""
    if diet_notice:
        yield {"type": "text", "text": diet_notice + "\n"}
    engine = session.get_bind()
    user_id = current_user.id or 0
    if client is None and (settings.chat_fast_path or settings.chat_local_only):
        try:
            local_result = await anyio.to_thread.run_sync(
                partial(
                    _local_chat_isolated,
                    engine,
                    user_id,
                    message,
                    settings.chat_local_only,
                )
            )
        except Exception:  # noqa: BLE001 - 本地快答失败不能拖垮云端兜底
            logger.exception("local chat fast path failed")
            local_result = {
                "handled": False,
                "text": "",
                "engine": "local",
                "intent": "local_error",
                "recommendations": [],
                "meal_plan": None,
            }
            if settings.chat_local_only:
                local_result["handled"] = True
                local_result["text"] = "本地快答暂时出错，请稍后再试或换一个问法。"
        if local_result.get("handled") or settings.chat_local_only:
            local_text = str(local_result.get("text") or "").strip()
            if local_text:
                yield {"type": "text", "text": local_text}
            yield {
                "type": "done",
                "finish_reason": "stop",
                "engine": "local",
                "meal_plan": local_result.get("meal_plan"),
                "recommendations": local_result.get("recommendations") or [],
            }
            return
    owns_client = client is None
    llm = client or LLMClient()
    exercise_recommended = False
    memory_enabled = bool(getattr(current_user, "memory_enabled", True))
    active_tools = [
        tool
        for tool in CHAT_TOOLS
        if memory_enabled
        or str(tool.get("function", {}).get("name", ""))
        != "manage_memory"
    ]
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt()},
        *((history or [])[-10:]),
        {"role": "user", "content": message},
    ]
    if memory_block and memory_enabled:
        messages[0]["content"] += memory_block
    elif not memory_enabled:
        messages[0]["content"] += (
            "\n\n【长期记忆已关闭】用户已在设置里关闭长期记忆：不要调用 "
            "manage_memory，也不要声称已经记住；仍可根据当前"
            "对话里用户刚说出的信息回答。"
        )
    if not bool(getattr(current_user, "prefer_high_quality_protein", True)):
        messages[0]["content"] += (
            "\n\n【优质蛋白优先已关闭】用户已在设置里关闭优质蛋白优先偏好：不要按优质蛋白"
            "给菜排序或在菜名旁加【优质蛋白优先】标签，也不要声称已按此偏好推荐；仍按用户的"
            "明确食材、目标、口味、收藏与安全限制正常推荐。"
        )
    successful_tools: list[str] = []
    tool_errors: list[str] = []
    collected_text: list[str] = []
    plan_retry_used = False
    meal_plan_intent = detect_meal_plan_intent(message)
    meal_plan_artifact: dict[str, Any] | None = None
    direct_plan_reply = False
    if meal_plan_intent is not None:
        # 周餐规划先由系统确定性执行，避免模型绕过工具、漏掉「下周」或自己编菜名。
        pre_arguments = meal_plan_intent.tool_arguments()
        if meal_plan_intent.refresh:
            pre_arguments["seed"] = int(time.time() * 1000) % 2_000_000_000
        pre_started = time.perf_counter()
        with tracing.start_span(
            "tool.build_meal_plan.pre", attributes={"tool.name": "build_meal_plan"}
        ) as pre_span:
            pre_result = await anyio.to_thread.run_sync(
                partial(
                    _execute_tool_isolated,
                    engine,
                    user_id,
                    "build_meal_plan",
                    pre_arguments,
                )
            )
            pre_duration_ms = (time.perf_counter() - pre_started) * 1000
            pre_failed = isinstance(pre_result, dict) and bool(pre_result.get("error"))
            metrics.record_tool_call("build_meal_plan", pre_duration_ms, ok=not pre_failed)
            tracing.set_attributes(
                pre_span,
                {"tool.duration_ms": round(pre_duration_ms, 1), "tool.ok": not pre_failed},
            )
            if pre_failed:
                tracing.mark_error(pre_span, "tool_error")
        yield {
            "type": "tool_call",
            "id": "meal_plan_auto",
            "name": "build_meal_plan",
            "arguments": pre_arguments,
            "result": pre_result,
            "duration_ms": round(pre_duration_ms, 1),
        }
        if pre_failed:
            message_text = (
                str(pre_result.get("error") or "")[:300] if isinstance(pre_result, dict) else ""
            )
            tool_errors.append("build_meal_plan")
            messages[0]["content"] += (
                "\n\n【系统已尝试生成本轮餐单，但工具返回错误】" + message_text
                + "\n请如实告诉用户这次没能生成餐单的原因，并给出可执行的下一步（例如完善档案或放宽条件）；"
                "不要凭记忆编造完整一周菜谱。"
            )
        else:
            successful_tools.append("build_meal_plan")
            meal_plan_artifact = build_meal_plan_artifact(pre_result)
            direct_plan_reply = meal_plan_artifact is not None
    if meal_plan_intent is not None:
        plan = None
    else:
        plan = turn_planner.build_turn_plan(message, current_user)
        if plan is not None:
            messages[0]["content"] += plan.to_prompt()
    round_limit = MAX_TOOL_ROUNDS + (1 if plan is not None else 0)
    if (
        fitness_service.profile_direction(current_user) == "fitness"
        and not fitness_service.selected_fitness_goals(current_user)
    ):
        messages[0]["content"] += (
            "\n\n当前用户已经选择健身模式，但还没选健身子目标。先直接回答用户现在问的事，"
            "不要在开头反问方向或目标；系统会在回答末尾追加一句目标询问。"
        )

    try:
        if direct_plan_reply and meal_plan_artifact is not None:
            # 周餐单日期/菜名/数字都以工具结果为准，直接确定性成文；不让模型把「下周三餐」误读成「下周三」。
            direct_text = meal_plan_fallback_text(meal_plan_artifact)
            collected_text.append(direct_text)
            yield {"type": "text", "text": direct_text}
            yield {
                "type": "done",
                "finish_reason": "stop",
                "engine": "planner",
                "meal_plan": meal_plan_artifact,
            }
            return
        for _round in range(round_limit):
            model_name = str(getattr(llm, "model", "unknown"))
            try:
                with tracing.start_span(
                    "llm.chat",
                    attributes={"llm.model": model_name, "llm.operation": "chat"},
                ) as llm_span:
                    text_parts: list[str] = []
                    first_token_ms: float | None = None
                    stream = None
                    for attempt in range(2):
                        stream_started = time.perf_counter()
                        text_parts = []
                        first_token_ms = None
                        try:
                            stream = llm.stream_chat(
                                messages,
                                tools=active_tools,
                                **chat_stream_options(getattr(llm, "model", "")),
                            )
                            async for delta in stream:
                                if first_token_ms is None:
                                    first_token_ms = (time.perf_counter() - stream_started) * 1000
                                    metrics.record_llm_first_token(model_name, first_token_ms)
                                text_parts.append(delta)
                            break
                        except LLMAPIError as exc:
                            retryable = exc.status_code in {429, 500, 502, 503, 504}
                            if attempt == 0 and retryable and not text_parts:
                                metrics.record_llm_error("LLMAPIError_retry")
                                await anyio.sleep(0.2)
                                continue
                            raise
                    if stream is None:  # pragma: no cover - 理论不可达
                        raise LLMError("LLM 流式调用未返回")
                    round_text = guard_health_output("".join(text_parts))
                    if round_text:
                        collected_text.append(round_text)
                        yield {"type": "text", "text": round_text}
                    usage = getattr(stream, "usage", None)
                    metrics.record_llm_usage(model_name, usage)
                    tokens = extract_usage_tokens(usage)
                    tracing.set_attributes(
                        llm_span,
                        {
                            "llm.first_token_ms": round(first_token_ms, 1) if first_token_ms is not None else None,
                            "llm.finish_reason": getattr(stream, "finish_reason", None),
                            "llm.usage.prompt_tokens": tokens["prompt_tokens"],
                            "llm.usage.completion_tokens": tokens["completion_tokens"],
                            "llm.usage.cached_prompt_tokens": tokens["cached_prompt_tokens"],
                            "llm.tool_call_count": len(
                                getattr(stream, "tool_calls", None) or []
                            ),
                        },
                    )
                await record_ai_usage_async(
                    engine,
                    user_id=user_id,
                    operation="chat",
                    model=model_name,
                    usage=usage,
                )
            except (LLMNotConfigured, LLMError) as exc:
                metrics.record_llm_error(type(exc).__name__)
                fallback = await anyio.to_thread.run_sync(
                    partial(
                        _fallback_chat_isolated,
                        engine,
                        user_id,
                        message,
                    )
                )
                fallback_text = guard_health_output(fallback["text"])
                if meal_plan_artifact:
                    intro = meal_plan_fallback_text(meal_plan_artifact)
                    if intro:
                        fallback_text = intro + "\n\n" + fallback_text
                needs_goal_followup = _needs_fitness_goal_followup(engine, user_id)
                if not exercise_recommended and not needs_goal_followup:
                    question = suggest_followup(
                        message,
                        successful_tools,
                        fallback_text,
                        has_meal_plan_card=meal_plan_artifact is not None,
                    )
                    if question:
                        fallback_text += "\n\n" + question
                yield {"type": "text", "text": fallback_text}
                if needs_goal_followup:
                    yield {"type": "text", "text": "\n\n" + FITNESS_GOAL_FOLLOWUP}
                yield {
                    "type": "done",
                    "finish_reason": "fallback",
                    "engine": fallback.get("engine", "rule"),
                    "error": str(exc),
                    "meal_plan": meal_plan_artifact,
                    "recommendations": fallback.get("recommendations") or [],
                }
                return

            if stream.finish_reason == "tool_calls" and stream.tool_calls:
                messages.append({
                    "role": "assistant",
                    "content": "".join(text_parts),
                    "tool_calls": [_tool_call_payload(c) for c in stream.tool_calls],
                })
                for call in stream.tool_calls:
                    tool_started = time.perf_counter()
                    with tracing.start_span(
                        f"tool.{call.name}", attributes={"tool.name": call.name}
                    ) as tool_span:
                        arguments: Any = {}
                        error: dict[str, str] | None = None
                        try:
                            arguments = json.loads(call.arguments or "{}")
                            if not isinstance(arguments, dict):
                                error = {"error": "工具参数必须是 JSON 对象"}
                        except (json.JSONDecodeError, TypeError):
                            error = {"error": "工具参数不是合法 JSON"}
                        result = error
                        if result is None:
                            result = await anyio.to_thread.run_sync(
                                partial(
                                    _execute_tool_isolated,
                                    engine,
                                    user_id,
                                    call.name,
                                    arguments,
                                )
                            )
                        tool_ok = not (
                            isinstance(result, dict) and result.get("error")
                        )
                        tool_duration_ms = (
                            time.perf_counter() - tool_started
                        ) * 1000
                        metrics.record_tool_call(
                            call.name, tool_duration_ms, ok=tool_ok
                        )
                        tracing.set_attributes(
                            tool_span,
                            {
                                "tool.duration_ms": round(tool_duration_ms, 1),
                                "tool.ok": tool_ok,
                            },
                        )
                        if not tool_ok:
                            tracing.mark_error(tool_span, "tool_error")
                    if tool_ok:
                        successful_tools.append(call.name)
                    else:
                        tool_errors.append(call.name)
                    if (
                        call.name == "get_fitness_advice"
                        and not (isinstance(result, dict) and result.get("error"))
                    ):
                        exercise_recommended = True
                    if call.name == "build_meal_plan" and tool_ok:
                        artifact = build_meal_plan_artifact(result)
                        if artifact is not None:
                            meal_plan_artifact = artifact
                    yield {
                        "type": "tool_call",
                        "id": call.id,
                        "name": call.name,
                        "arguments": arguments if isinstance(arguments, dict) else call.arguments,
                        "result": result,
                        "duration_ms": round(tool_duration_ms, 1),
                    }
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": tool_result_to_json(tool_result_for_model(call.name, result)),
                    })
                continue

            if plan is not None and not plan_retry_used:
                missing = plan.missing_required(successful_tools)
                if missing:
                    plan_retry_used = True
                    messages.append({"role": "assistant", "content": "".join(text_parts)})
                    messages.append({
                        "role": "user",
                        "content": f"【工作计划校验未通过】{plan.replan_hint}（缺少成功工具：{'、'.join(missing)}）"
                        "这是内部校验提示，不要向用户提起本句。",
                    })
                    continue
            if meal_plan_artifact and not "".join(collected_text).strip():
                plan_only_text = meal_plan_fallback_text(meal_plan_artifact)
                if plan_only_text:
                    collected_text.append(plan_only_text)
                    yield {"type": "text", "text": plan_only_text}
            if (
                exercise_recommended
                and not "".join(text_parts).rstrip().endswith(exercise_engine.SCENE_PROMPT)
            ):
                yield {"type": "text", "text": "\n\n" + exercise_engine.SCENE_PROMPT}
            needs_goal_followup = _needs_fitness_goal_followup(engine, user_id)
            if needs_goal_followup:
                yield {"type": "text", "text": "\n\n" + FITNESS_GOAL_FOLLOWUP}
            if not exercise_recommended and not needs_goal_followup:
                question = suggest_followup(
                    message,
                    successful_tools,
                    "\n".join(collected_text),
                    has_meal_plan_card=meal_plan_artifact is not None,
                )
                if question:
                    collected_text.append(question)
                    yield {"type": "text", "text": "\n\n" + question}
            if plan is not None:
                check = turn_planner.verify_turn(
                    plan,
                    tools_used=successful_tools,
                    tool_errors=tool_errors,
                    final_text="\n".join(collected_text),
                )
                metrics.record_plan_check(plan.kind, bool(check["ok"]))
            yield {
                "type": "done",
                "finish_reason": stream.finish_reason or "stop",
                "meal_plan": meal_plan_artifact,
            }
            return

        if plan is not None:
            metrics.record_plan_check(plan.kind, False)
        # 轮次用尽不再把问题甩回用户：禁用工具做一次收尾生成，务必给出可用回答。
        messages.append({
            "role": "user",
            "content": (
                "【收尾指令】本轮不再允许调用任何工具。请直接基于上面已获得的工具结果和"
                "对话内容，用中文给出对用户有用的最终回答；即使搜索结果不理想，也要给出"
                "可行的建议或家常做法，不要说无法回答，不要让用户换个说法再问。"
            ),
        })
        used_local_fallback = False
        try:
            final_stream = llm.stream_chat(
                messages,
                **chat_stream_options(getattr(llm, "model", "")),
            )
            final_text = guard_health_output(
                "".join([delta async for delta in final_stream])
            )
        except (LLMNotConfigured, LLMError) as exc:
            metrics.record_llm_error(type(exc).__name__)
            final_text = ""
        if not final_text:
            # 收尾生成也失败时，用本地推荐给出真实内容，而不是一句"停在这里"。
            fallback = await anyio.to_thread.run_sync(
                partial(_fallback_chat_isolated, engine, user_id, message)
            )
            final_text = guard_health_output(fallback["text"])
            used_local_fallback = True
        if used_local_fallback and meal_plan_artifact:
            intro = meal_plan_fallback_text(meal_plan_artifact)
            if intro:
                final_text = intro + "\n\n" + final_text
        needs_goal_followup = _needs_fitness_goal_followup(engine, user_id)
        if not exercise_recommended and not needs_goal_followup:
            question = suggest_followup(
                message,
                successful_tools,
                final_text,
                has_meal_plan_card=meal_plan_artifact is not None,
            )
            if question:
                final_text += "\n\n" + question
        collected_text.append(final_text)
        yield {"type": "text", "text": final_text}
        if needs_goal_followup:
            yield {"type": "text", "text": "\n\n" + FITNESS_GOAL_FOLLOWUP}
        yield {
            "type": "done",
            "finish_reason": "max_tool_rounds",
            "meal_plan": meal_plan_artifact,
        }
    finally:
        if owns_client:
            await llm.aclose()
