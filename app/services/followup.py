"""回答收尾追问：只在有自然、可执行的下一步时问一句。

系统提示词负责让模型自己判断；这里按本轮成功工具做确定性兜底，
避免模型漏问，同时避免在已经问过、医疗红线或没有合适延伸时硬问。
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# 这些是医疗红线/急症回复，不应再追加任何互动式问题。
_MEDICAL_STOP_PHRASES = (
    "请及时咨询专业医生或注册营养师",
    "我无法提供医疗诊断与治疗方案",
    "无法提供医疗诊断",
    "请立即就医",
    "请马上就医",
    "请尽快就医",
    "立即拨打120",
    "立即拨打 120",
    "拨打120",
    "拨打 120",
    "叫救护车",
    "急诊科",
)

# 用户明确表示只想要答案时，不追问。
_NO_FOLLOWUP_PHRASES = (
    "别问",
    "不要问",
    "不用问",
    "别追问",
    "不要追问",
    "只回答",
    "直接回答",
    "只要答案",
    "别废话",
)

_ASKING_PHRASES = re.compile(
    r"(要不要|需要我|是否需要|想不想|要我帮|可以吗|好不好|行吗|对吗|是吗)"
)
_TRAILING_PARTICLE = re.compile(r"(吗|呢|么)[。.!！\s]*$")
_URL_PATTERN = re.compile(r"https?://[^\s<>()\[\]{}，。；、]+")
_NO_RESULT_PHRASES = (
    "没有找到",
    "没找到",
    "未找到",
    "无结果",
    "没有结果",
    "没查到",
    "没有查到",
    "暂无数据",
    "暂无结果",
)

# 同一个回答只补一个问题。顺序代表多工具同时成功时的优先级。
_TOOL_FOLLOWUPS: tuple[tuple[frozenset[str], str], ...] = (
    (
        frozenset({"health_rules"}),
        "要不要我根据这份健康记录，帮你调整本周的饮食？",
    ),
    (
        frozenset({"get_health_report"}),
        "要不要我根据这份记录，帮你调整接下来的饮食？",
    ),
    (
        frozenset({"get_daily_progress"}),
        "要不要我按剩余额度，推荐下一餐？",
    ),
    (
        frozenset({"log_meal", "log_exercise"}),
        "要不要我看看你今天还差多少热量和蛋白质？",
    ),
    (
        frozenset({"get_weekly_report", "get_monthly_report"}),
        "要不要我根据这份报告，帮你调整接下来一周的饮食？",
    ),
    (
        frozenset({"get_risk_review"}),
        "要不要我根据复盘结果，帮你调整下一周的饮食？",
    ),
    (
        frozenset({"get_health_rules"}),
        "要不要我按这些规则，帮你检查一下本周的餐单？",
    ),
    (
        frozenset({"get_day_targets"}),
        "要不要我按这个标准，帮你排一份明天的一日三餐？",
    ),
    (
        frozenset({"set_fitness_scene"}),
        "要不要我按这个场景，重新推荐今天的训练？",
    ),
    (
        frozenset({"set_chronic_tags"}),
        "要不要我按这些标签，帮你看一下本周的饮食风险？",
    ),
    (
        frozenset({"set_fitness_goals", "set_health_mode"}),
        "要不要我按这个设置，帮你安排明天的一日三餐？",
    ),
    (
        frozenset({"query_nutrition", "search_food_data"}),
        "要不要我把这个数值和你今天的摄入对一下？",
    ),
    (
        frozenset({"lookup_nutrition"}),
        "要不要我把这个数值和你今天的摄入对一下？",
    ),
    (
        frozenset({"web_search", "fetch_webpage"}),
        "要不要我把这些信息整理成一份可执行清单？",
    ),
    (
        frozenset({"web_lookup"}),
        "要不要我把这些信息整理成一份可执行清单？",
    ),
    (
        frozenset({"recommend_recipes"}),
        "要不要我挑其中一道，展开详细做法？",
    ),
    (
        frozenset({"get_recipe"}),
        "要不要我把用料和步骤整理成一份做菜清单？",
    ),
    (
        frozenset({"generate_recipe"}),
        "要不要我帮你把这道菜保存成「我的菜谱」？",
    ),
    (
        frozenset({"list_my_recipes"}),
        "要不要我挑一道，帮你展开做法？",
    ),
    (
        frozenset({"replace_recipe_ingredient"}),
        "要不要我把替换后的版本保存成一份新菜谱？",
    ),
    (
        frozenset({"build_meal_plan"}),
        "需要我按这份餐单整理采购清单吗？",
    ),
)


def _already_asked(text: str) -> bool:
    """回答里已经有问句/选择提示时，不再追加第二个问题。"""
    plain = _URL_PATTERN.sub("", text)
    if "?" in plain or "？" in plain:
        return True
    if "请选择" in plain:
        return True
    tail = re.sub(r"\s+", "", plain[-240:])
    if _ASKING_PHRASES.search(tail):
        return True
    return bool(_TRAILING_PARTICLE.search(plain.strip()))


def _medical_stop(text: str) -> bool:
    return any(phrase in text for phrase in _MEDICAL_STOP_PHRASES)


def _tool_question(tools_used: Iterable[str], *, has_meal_plan_card: bool) -> str:
    used = set(tools_used)
    for names, question in _TOOL_FOLLOWUPS:
        if names & used:
            if has_meal_plan_card and "build_meal_plan" in names:
                continue
            return question
    return ""


def suggest_followup(
    message: str,
    tools_used: Iterable[str],
    final_text: str,
    *,
    has_meal_plan_card: bool = False,
) -> str:
    """返回一句贴合当前回答的追问；没有自然延伸时返回空字符串。"""
    text = (final_text or "").strip()
    if (
        not text
        or _already_asked(text)
        or _medical_stop(text)
        or any(phrase in text for phrase in _NO_RESULT_PHRASES)
    ):
        return ""
    if any(phrase in (message or "") for phrase in _NO_FOLLOWUP_PHRASES):
        return ""
    return _tool_question(tools_used, has_meal_plan_card=has_meal_plan_card)
