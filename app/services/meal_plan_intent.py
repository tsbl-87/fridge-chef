"""餐单请求的确定性意图识别。

聊天里「帮我规划下周三餐」「安排一下下周一日三餐」这类说法，只靠大模型
自觉调用工具并不可靠：计划层关键词没覆盖时，模型能绕过 build_meal_plan
直接凭记忆编一份菜谱。这里把周度餐单请求解析成明确的 scope / start /
day_type，由 run_agent 预先生成餐单，LLM 只负责解释与建议。

识别刻意保守：只有明确的「一周/下周 + 餐单类诉求」才命中，普通问答、
单餐推荐和回顾类问题（如「一周吃了什么」）不拦截。
"""

from __future__ import annotations

from dataclasses import dataclass

_NEXT_WEEK_MARKERS = (
    "下周", "下星期", "下个星期", "下个礼拜", "下礼拜", "下一周", "下个周",
)
_THIS_WEEK_MARKERS = ("本周", "这周", "这一周", "本星期", "这星期", "这个星期")
_WEEK_MARKERS = (
    *_NEXT_WEEK_MARKERS,
    *_THIS_WEEK_MARKERS,
    "未来一周", "未来7天", "未来七天", "接下来一周", "接下来7天", "接下来七天",
    "一周", "一星期", "7天", "七天", "整周", "全周",
)

# 明确的「餐单产物」名词：单独出现 + 周度时间词就足以判断是周餐规划。
_EXPLICIT_PLAN_NOUNS = (
    "食谱", "餐单", "菜单", "三餐", "一日三餐", "菜谱", "伙食",
    "饮食安排", "饮食计划", "饮食规划", "用餐安排", "吃饭安排",
    "早中晚餐", "早餐午餐晚餐",
)
_FOOD_WORDS = (
    "餐", "饭", "饮食", "菜", "早餐", "午餐", "晚餐", "早饭", "午饭", "晚饭", "伙食",
)
_PLAN_VERBS = (
    "规划", "安排", "计划", "制定", "排", "设计", "准备", "做", "推荐", "给", "来",
)
_ASK_PATTERNS = (
    "吃什么", "吃啥", "吃点什么", "怎么吃", "如何吃", "怎么安排", "如何安排",
    "怎么搭配", "配什么", "有什么推荐",
)
# 回顾/提醒类问题不当作「生成餐单」请求。
_REVIEW_MARKERS = (
    "总结", "复盘", "报告", "统计", "分析", "评价", "摄入", "超标", "吃了",
    "吃了几", "热量多少", "多少卡", "卡路里", "血糖", "体重变化",
)
_BUDGET_WORDS = ("省钱", "便宜", "平价", "学生", "预算", "经济", "实惠", "不贵")
_QUICK_WORDS = ("快手", "简单", "省时", "好做", "容易", "不费时", "快速", "省事")
_LIGHT_WORDS = ("低卡", "清淡", "少油", "减脂", "减肥", "控油", "低脂", "轻食")
_REFRESH_WORDS = (
    "换一批", "换一批菜", "换一份", "换换口味", "来点不一样的", "随机",
    "重新随机", "换换",
)


@dataclass(frozen=True)
class MealPlanIntent:
    """一轮聊天的周餐规划意图（start 为相对日期关键词）。"""

    scope: str = "week"
    start: str = "today"
    day_type: str | None = None
    preferences: tuple[str, ...] = ()
    refresh: bool = False

    def tool_arguments(self) -> dict[str, object]:
        arguments: dict[str, object] = {"scope": self.scope, "start": self.start}
        if self.day_type:
            arguments["day_type"] = self.day_type
        if self.preferences:
            arguments["preferences"] = list(self.preferences)
        return arguments


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)


def detect_meal_plan_intent(message: str) -> MealPlanIntent | None:
    """只识别周度餐单规划请求；其余请求返回 None 走普通聊天链路。"""
    text = str(message or "").strip()
    if not text or not _has(text, _WEEK_MARKERS):
        return None
    if _has(text, _REVIEW_MARKERS):
        return None

    explicit_noun = _has(text, _EXPLICIT_PLAN_NOUNS)
    ask_style = _has(text, _ASK_PATTERNS)
    verb_style = _has(text, _PLAN_VERBS) and _has(text, _FOOD_WORDS)
    if not (explicit_noun or ask_style or verb_style):
        return None

    if _has(text, _NEXT_WEEK_MARKERS):
        start = "next_week"
    elif _has(text, _THIS_WEEK_MARKERS):
        start = "this_week"
    else:
        start = "today"

    day_type: str | None = None
    if "训练日" in text:
        day_type = "training"
    elif "休息日" in text:
        day_type = "rest"
    elif "普通日" in text:
        day_type = "normal"
    preferences: list[str] = []
    if _has(text, _BUDGET_WORDS):
        preferences.append("budget")
    if _has(text, _QUICK_WORDS):
        preferences.append("quick")
    if _has(text, _LIGHT_WORDS):
        preferences.append("light")
    return MealPlanIntent(
        scope="week",
        start=start,
        day_type=day_type,
        preferences=tuple(preferences),
        refresh=_has(text, _REFRESH_WORDS),
    )
