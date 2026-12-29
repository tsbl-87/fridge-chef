"""对话本地快答：不调用模型，按确定性逻辑完成意图识别、资料读取、计算与成文。

目标是给常见饮食对话一个完整答案，并尽量控制在 1 秒内完成；本地无法完整回答的
开放问题由 run_agent 继续交给云端模型，配置了 CHAT_LOCAL_ONLY=1 时才完全跳过云端。
"""

from __future__ import annotations

import re
import time
from typing import Any

from sqlmodel import Session

from app.models import User
from app.services import fitness as fitness_service
from app.services.common_dishes import (
    dish_line,
    needs_diet_question,
    recommend_common_dishes,
)
from app.services.favorite_profile import build_favorite_profile
from app.services.meal_plan_artifact import (
    build_meal_plan_artifact,
    meal_plan_fallback_text,
)
from app.services.meal_plan_intent import detect_meal_plan_intent
from app.services.tools import execute_tool

MODE_LABELS = {"healthy": "爱吃", "fitness": "健身", "medical": "医疗健康"}
_SEX_LABELS = {"male": "男", "female": "女"}
_GOAL_LABELS = getattr(fitness_service, "GOAL_LABELS", {})
_ACTIVITY_LABELS = getattr(fitness_service, "ACTIVITY_LABELS", {})
_CONDITION_WORDS = ("2型糖尿病", "糖尿病", "高血压", "痛风", "高脂血症", "高血脂")
_RECIPE_RECOMMENDATION_WORDS = (
    "吃什么", "吃啥", "吃点什么", "能做什么", "做什么菜", "来道", "来一道",
    "来几道", "家常菜", "下饭菜", "菜谱", "食谱", "减肥餐", "减脂餐", "增肌餐",
    "健身餐", "换一道", "有什么菜",
)

_GREETING_RE = re.compile(r"^(你好|您好|嗨|哈喽|hi|hello|hey)[\s!！。,.，、~～]*$", re.I)
_THANKS_RE = re.compile(r"^(谢谢|谢谢你|感谢|多谢|辛苦了)[\s!！。,.，、~～]*$")
_HELP_RE = re.compile(r"(你能做什么|你会什么|有什么功能|怎么用|使用帮助|帮助|功能有哪些)")
_MODE_QUERY_RE = re.compile(r"(当前|现在|我).{0,4}(是什么|什么|哪个).{0,2}(模式|对话)")
_SWITCH_RE = re.compile(
    r"^(?:我要|我想|请帮我|请|帮我|麻烦)?"
    r"(?:切换|切到|换到|进入|回到|改为|改成|换成)"
    r"(?:到|为|至)?"
    r"(健身|医疗健康|医疗|爱吃|普通|健康饮食)"
    r"(?:模式|对话)?[。.!！~～\s]*$"
)

_GREETING_TEXT = (
    "你好，我是好好吃饭。我可以按你的档案推荐菜谱、安排今天/明天三餐或每周餐单，"
    "也能记餐、查进度、记体重和运动；健身档案与医疗病例只在对应模式里开放。你想先做哪件事？"
)
_HELP_TEXT = (
    "我可以直接处理这些饮食任务：按档案推荐菜谱、规划今天/明天三餐或每周餐单、查今日进度与营养、"
    "记餐/记体重/记运动、选择健身目标、按病例查慢病饮食规则，以及切换对话模式。\n"
    "请把问题说得更具体一些，例如「推荐几道高蛋白的家常菜」「帮我规划明天三餐」「今天还能吃多少」。"
)


def _answer(
    text: str,
    *,
    intent: str,
    recommendations: list[dict[str, Any]] | None = None,
    meal_plan: dict[str, Any] | None = None,
    handled: bool = True,
) -> dict[str, Any]:
    return {
        "handled": handled,
        "text": text,
        "engine": "local",
        "intent": intent,
        "recommendations": recommendations or [],
        "meal_plan": meal_plan,
    }


def _direction(user: User) -> str:
    return fitness_service.profile_direction(user)


def _mode_restricted(user: User, *, subject: str) -> str:
    current = MODE_LABELS.get(_direction(user), "爱吃")
    if subject == "fitness":
        return (
            f"当前是{current}对话，不能查看或保存健身档案。健身档案只在「健身」对话中开放，"
            "请先切换到健身模式。"
        )
    return (
        f"当前是{current}对话，不能查看或更新医疗病例。医疗病例只在「医疗健康」对话中开放，"
        "请先切换到医疗健康模式。"
    )


def _is_profile_query(text: str) -> bool:
    if any(word in text for word in ("健身档案", "身体档案", "运动档案", "我的档案")):
        return True
    if any(word in text for word in ("每日目标", "营养目标", "健身目标", "身体数据")):
        return any(
            word in text for word in ("我的", "查看", "看看", "显示", "查一下", "目前", "现在")
        )
    if "我的目标" in text:
        return any(word in text for word in ("是什么", "是多少", "查看", "看看", "显示", "多少"))
    return False


def _is_case_query(text: str) -> bool:
    return any(
        word in text for word in ("病例", "医嘱", "慢病标签", "慢病情况", "医疗档案", "健康规则")
    )


def _is_case_discussion(text: str) -> bool:
    if not any(word in text for word in _CONDITION_WORDS):
        return False
    return any(
        word in text
        for word in (
            "我有", "慢病", "能吃", "不能吃", "红黑榜", "风险", "饮食原则",
            "控糖", "控盐", "降压", "饮食", "忌口",
        )
    )


def _profile_summary(user: User) -> str:
    if _direction(user) != "fitness":
        return _mode_restricted(user, subject="fitness")
    profile = fitness_service.profile_dict(user)
    if profile is None:
        return (
            "当前是健身对话，但身体档案还没填完整（需要性别、年龄、身高、体重和活动量）。"
            "补齐后我就能给你档案摘要和每日热量/蛋白质目标。"
        )
    targets = fitness_service.targets_for_user(user) or {}
    goals = [
        _GOAL_LABELS.get(goal, goal) for goal in (profile.get("fitness_goals") or [])
    ]
    primary = _GOAL_LABELS.get(profile.get("goal") or "maintain", profile.get("goal") or "保持")
    sex = _SEX_LABELS.get(profile.get("sex") or "", profile.get("sex") or "未填")
    activity = _ACTIVITY_LABELS.get(
        profile.get("activity_level") or "", profile.get("activity_level") or "未填"
    )
    lines = [
        "当前是健身对话，你的健身档案：",
        f"- 目标：{'、'.join(goals) if goals else '未选择健身子目标'}；主目标：{primary}。",
        f"- 身体数据：{sex}，{profile.get('age')} 岁，{profile.get('height_cm'):g} cm，"
        f"{profile.get('weight_kg'):g} kg，活动量：{activity}。",
    ]
    if profile.get("training_days_per_week"):
        lines.append(f"- 每周训练：{profile['training_days_per_week']} 天。")
    if targets:
        lines.append(
            f"- 每日参考：约 {targets.get('calorie_target_kcal')} kcal，"
            f"蛋白质约 {targets.get('protein_target_g')} g（估算）。"
        )
    lines.append(
        "- 口味：" + ("、".join(profile.get("taste_prefs") or []) or "未设置")
        + "；过敏原：" + ("、".join(profile.get("allergens") or []) or "未设置")
        + "；饮食限制：" + ("、".join(profile.get("dietary_restrictions") or []) or "未设置")
        + "。"
    )
    lines.append("营养数字为估算；病例与医嘱不在健身档案中显示。")
    return "\n".join(lines)


def _case_summary(user: User, session: Session) -> str:
    if _direction(user) != "medical":
        return _mode_restricted(user, subject="medical")
    result = execute_tool(
        "health_rules", {"action": "rules"}, current_user=user, session=session
    )
    if not isinstance(result, dict) or result.get("error"):
        return str(result.get("error") if isinstance(result, dict) else result)
    labels = result.get("labels") or []
    notes = str(result.get("medical_notes") or "").strip()
    limits = result.get("limits") or {}
    limit_parts: list[str] = []
    if limits.get("sodium_mg"):
        limit_parts.append(f"钠约 {limits['sodium_mg']:g} mg")
    if limits.get("added_sugar_g"):
        limit_parts.append(f"添加糖约 {limits['added_sugar_g']:g} g")
    if limits.get("purine_mg"):
        limit_parts.append(f"嘌呤约 {limits['purine_mg']:g} mg（估算）")
    if limits.get("fat_g"):
        limit_parts.append(f"脂肪约 {limits['fat_g']:g} g")
    lines = [
        "当前是医疗健康对话，你的病例记录：",
        "- 慢病标签：" + ("、".join(labels) if labels else "未设置"),
        "- 医嘱/疾病相关饮食说明：" + (notes or "未填写"),
    ]
    if limit_parts:
        lines.append("- 通用每日饮食上限（估算）：" + "；".join(limit_parts) + "。")
    advice = result.get("meal_order_advice") or []
    if advice:
        lines.append("- 饮食建议：" + "；".join(str(item) for item in advice[:2]))
    lines.append(str(result.get("disclaimer") or "以上仅作饮食参考，不替代医生。"))
    return "\n".join(lines)


def _switch_mode(user: User, session: Session, target: str) -> str:
    direction = {"健身": "fitness", "医疗健康": "medical", "医疗": "medical", "爱吃": "healthy", "普通": "healthy", "健康饮食": "healthy"}[target]
    goals = (
        fitness_service.selected_fitness_goals(user) if direction == "fitness" else None
    )
    primary = (user.goal or "maintain") if direction == "fitness" else None
    try:
        fitness_service.apply_profile_direction(
            user, direction, fitness_goals=goals, primary_goal=primary
        )
    except ValueError as exc:
        return str(exc)
    session.add(user)
    session.commit()
    session.refresh(user)
    if direction == "fitness":
        if goals:
            return (
                "已切换到健身模式。当前健身目标："
                + "、".join(_GOAL_LABELS.get(goal, goal) for goal in goals)
                + "。你可以继续问我今天练什么、查看健身档案或推荐菜谱。"
            )
        return (
            "已切换到健身模式。还没选择健身子目标；告诉我增肌、减脂、塑形等目标，"
            "我会把每日热量和蛋白质目标算准。"
        )
    if direction == "medical":
        return (
            "已切换到医疗健康模式。这里可以查看或更新病例、慢病饮食规则；"
            "只做饮食参考，不诊断、不开药，不能替代医生。"
        )
    return "已切换到爱吃模式。可以问我今天吃什么、查营养或记一餐。"


def _basis_line(user: User) -> str:
    direction = _direction(user)
    avoid: list[str] = []
    if getattr(user, "allergens", None):
        avoid.extend(str(item) for item in user.allergens if item)
    if getattr(user, "dietary_restrictions", None):
        avoid.extend(str(item) for item in user.dietary_restrictions if item)
    if direction == "fitness":
        profile = fitness_service.profile_dict(user) or {}
        targets = fitness_service.targets_for_user(user) or {}
        goals = [
            _GOAL_LABELS.get(goal, goal) for goal in (profile.get("fitness_goals") or [])
        ]
        if targets:
            basis = (
                f"依据：健身档案目标「{'、'.join(goals) if goals else '保持'}」，"
                f"每日参考约 {targets.get('calorie_target_kcal')} kcal、"
                f"蛋白质约 {targets.get('protein_target_g')} g（估算）"
            )
        else:
            basis = "依据：健身档案还不完整，先按均衡饮食给建议，不编造热量和蛋白质数字"
    elif direction == "medical":
        from app.services.medical_rules import chronic_labels

        labels = chronic_labels(list(user.chronic_tags or []))
        notes = str(user.medical_notes or "").strip()
        basis = "依据：医疗健康病例"
        if labels:
            basis += "（慢病标签：" + "、".join(labels) + "）"
        if notes:
            basis += "，医嘱：" + notes
    else:
        basis = "依据：爱吃优先、营养均衡"
    if direction != "medical" and (user.chronic_tags or []):
        basis += "；同时按饮食安全约束筛选"
    if avoid:
        basis += "；已避开过敏原/忌口：" + "、".join(dict.fromkeys(avoid))
    else:
        basis += "；未设置过敏原/忌口"
    return basis + "。"


def _wants_recipe_recommendation(text: str) -> bool:
    if any(word in text for word in _RECIPE_RECOMMENDATION_WORDS):
        return True
    return "推荐" in text and any(
        word in text for word in ("吃", "菜", "餐", "食谱", "食材")
    )


def _recipe_empty_guidance(
    user: User, *, session: Session | None = None, query: str = ""
) -> str:
    """菜谱库为空时也要给具体菜名：改用常见菜品参考库，并主动问一次忌口。"""
    direction = _direction(user)
    lines = [_basis_line(user)]
    profile = build_favorite_profile(session, user.id or 0) if session is not None else None
    dishes = recommend_common_dishes(user, limit=3, query=query, profile=profile)
    if direction == "fitness":
        targets = fitness_service.targets_for_user(user) or {}
        if targets:
            lines.append(
                f"你的菜谱库还没有菜。按每日约 {targets.get('calorie_target_kcal')} kcal、"
                f"蛋白质约 {targets.get('protein_target_g')} g，先给你几道常吃的菜："
            )
        else:
            lines.append(
                "你的菜谱库还没有菜，健身档案也不完整，我先按均衡家常菜给你几道："
            )
    elif direction == "medical":
        lines.append(
            "你的菜谱库还没有菜。先按清淡、少油盐的方向给你几道常见的菜，"
            "具体仍请按你的病例和医嘱来选："
        )
    else:
        lines.append("你的菜谱库还没有菜，先按大家常吃的家常菜给你挑几道：")
    if dishes:
        lines.extend(dish_line(index, dish) for index, dish in enumerate(dishes, 1))
        lines.append("这几道搭配着吃，蛋白和蔬菜都有；营养是每份估算，仅供参考。")
    if needs_diet_question(user):
        lines.append(
            "对了，你有没有忌口或过敏？直接告诉我（比如「我不吃香菜」「对虾过敏」），"
            "我记下来，以后推荐会自动避开。"
        )
    lines.append("把常做的菜存进「我的菜谱」后，我还能按你的档案算份量和热量。")
    return "\n".join(lines)


def _adult_daily_guidance(
    user: User, session: Session, *, scope: str, query: str = ""
) -> dict[str, Any]:
    """档案没填全时的兜底：按普通成年人的日常搭配给具体建议，不按目标编造热量数字。"""
    profile = build_favorite_profile(session, user.id or 0)
    dishes = recommend_common_dishes(user, limit=3, query=query, profile=profile)
    lines = [_basis_line(user)]
    lines.append(
        "你的身体档案还没填全，我先按普通成年人的日常搭配给建议，不按目标编热量数字："
    )
    lines.append("早餐：主食配蛋白和一点水果，比如燕麦牛奶加水煮蛋、再抓一小把坚果。")
    if dishes:
        lines.append("午餐和晚餐从这几道里挑着搭，一荤一素再加主食：")
        lines.extend(dish_line(index, dish) for index, dish in enumerate(dishes, 1))
    lines.append("每顿按「有蛋白、有蔬菜、主食一小碗」配，油盐别放重，份量随你平时的饭量调。")
    if scope == "week":
        lines.append("先把一天的框架定下来，填完档案我再按你的目标排整周菜单。")
    else:
        lines.append("在「健身档案」填好性别、年龄、身高、体重和活动量后，我能按你的热量和蛋白质目标算份量。")
    if needs_diet_question(user):
        lines.append(
            "顺便问一句：有没有忌口或过敏？告诉我一声（比如「不吃香菜」「对虾过敏」），我记下来，之后都会避开。"
        )
    return _answer("\n".join(lines), intent="meal_plan_reference")


def _meal_plan_answer(
    args: dict[str, Any], *, user: User, session: Session, label: str
) -> dict[str, Any]:
    result = execute_tool(
        "build_meal_plan", args, current_user=user, session=session
    )
    if isinstance(result, dict) and result.get("error"):
        error = str(result["error"])
        if "身体档案还不完整" in error:
            return _adult_daily_guidance(
                user, session, scope=str(args.get("scope") or "day")
            )
        return _answer(error, intent="meal_plan_error")
    artifact = build_meal_plan_artifact(result)
    if artifact is None:
        message = result.get("message") if isinstance(result, dict) else ""
        return _answer(
            str(message or "这次没能生成餐单，请先完善档案和菜谱。"),
            intent="meal_plan_error",
        )
    text = meal_plan_fallback_text(artifact)
    basis = _basis_line(user)
    if basis and basis not in text:
        text = basis + "\n" + text
    return _answer(text, intent=label, meal_plan=artifact)


def _day_plan_requested(text: str) -> bool:
    if not any(word in text for word in ("今天", "今日", "明天", "明日", "全天", "一天")):
        return False
    if any(
        word in text
        for word in (
            "回顾", "复盘", "报告", "统计", "超标", "吃了", "摄入", "热量多少",
            "多少卡", "卡路里",
        )
    ):
        return False
    if any(word in text for word in ("三餐", "餐单", "饮食安排", "饮食计划")):
        return True
    return any(word in text for word in ("规划", "安排", "计划", "制定")) and any(
        word in text for word in ("餐", "饭", "饮食", "菜")
    )


def local_chat_answer(
    message: str,
    *,
    current_user: User,
    session: Session,
    local_only: bool = False,
) -> dict[str, Any]:
    """返回本地快答结果；handled=False 表示本地无法完整回答，应交给云端模型。"""
    from app.services.health_diet import screen_health_question

    text = (message or "").strip()
    if not text:
        return _answer("请告诉我你想问的饮食、健身或健康记录问题。", intent="empty")
    screening = screen_health_question(text)
    if screening.get("blocked"):
        return _answer(str(screening.get("message") or ""), intent="health_redline")
    if _GREETING_RE.match(text):
        return _answer(_GREETING_TEXT, intent="greeting")
    if _THANKS_RE.match(text):
        return _answer("不客气。还需要我帮你安排一餐、看今日进度或推荐菜谱吗？", intent="thanks")
    if _HELP_RE.search(text) and len(text) <= 30:
        return _answer(_HELP_TEXT, intent="help")
    if _MODE_QUERY_RE.search(text) and len(text) <= 30:
        current = MODE_LABELS.get(_direction(current_user), "爱吃")
        return _answer(
            f"你当前是「{current}」对话。健身档案只在健身对话开放，医疗病例只在医疗健康对话开放；"
            "「今天练什么」一般健康功能各模式都可看。要切换时直接说「切换到健身模式」等。",
            intent="mode_query",
        )
    switch = _SWITCH_RE.match(text)
    if switch:
        return _answer(
            _switch_mode(current_user, session, switch.group(1)), intent="mode_switch"
        )
    if _is_profile_query(text):
        return _answer(_profile_summary(current_user), intent="profile")
    if _is_case_query(text):
        return _answer(_case_summary(current_user, session), intent="case")
    if _is_case_discussion(text) and _direction(current_user) != "medical":
        return _answer(_mode_restricted(current_user, subject="medical"), intent="case_restricted")

    week_intent = detect_meal_plan_intent(text)
    if week_intent is not None:
        args = week_intent.tool_arguments()
        if week_intent.refresh:
            args["seed"] = int(time.time() * 1000) % 2_000_000_000
        return _meal_plan_answer(
            args, user=current_user, session=session, label="week_meal_plan"
        )
    if _day_plan_requested(text):
        day_type = None
        if "训练日" in text:
            day_type = "training"
        elif "休息日" in text:
            day_type = "rest"
        elif "普通日" in text:
            day_type = "normal"
        args = {"scope": "day"}
        if day_type:
            args["day_type"] = day_type
        return _meal_plan_answer(
            args, user=current_user, session=session, label="day_meal_plan"
        )

    from app.services.agent import fallback_chat

    result = fallback_chat(
        text,
        current_user=current_user,
        session=session,
        allow_web=False,
        local_only=True,
    )
    local_intent = result.get("local_intent")
    if local_intent == "recipe_recommendation":
        if not _wants_recipe_recommendation(text):
            return _unhandled(local_only)
        if not result.get("recommendations"):
            return _answer(
                _recipe_empty_guidance(current_user, session=session, query=text),
                intent="recipe_empty",
            )
        result["text"] = _basis_line(current_user) + "\n" + result["text"]
        if needs_diet_question(current_user):
            result["text"] += (
                "\n顺便问一下：你有没有忌口或过敏？告诉我一声（比如「不吃香菜」「对虾过敏」），"
                "我记进档案，之后推荐都避开。"
            )
    elif local_intent == "recipe_empty":
        result["text"] = _recipe_empty_guidance(current_user, session=session, query=text)
    elif local_intent in {"recipe_missing", "network_unavailable"} and not local_only:
        return _unhandled(local_only)
    result = dict(result)
    result["engine"] = "local"
    result["handled"] = True
    result.setdefault("intent", local_intent or "local")
    return result


def _unhandled(local_only: bool) -> dict[str, Any]:
    if local_only:
        return _answer(
            _HELP_TEXT
            + "\n当前是纯本地快速模式，不调用云端模型；这个问题超出本地规则能完整回答的范围。",
            intent="local_unhandled",
            handled=True,
        )
    return _answer("", intent="cloud_fallback", handled=False)
