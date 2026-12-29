"""从聊天里识别过敏原和忌口，并写入用户档案。

只在用户自己说出「对虾过敏」「我不吃香菜」这类明确表达时写入；识别不到就什么都不改。
写入的是 User.allergens / User.dietary_restrictions，之后的推荐、餐单和聊天都会自动避开。
"""

from __future__ import annotations

import re

from sqlmodel import Session

from app.models import User

# 过敏原统一存中文名；同义词只用于识别。
_ALLERGEN_CANON: dict[str, tuple[str, ...]] = {
    "花生": ("花生", "花生酱", "花生米"),
    "坚果": ("坚果", "核桃", "杏仁", "腰果", "榛子", "开心果", "松子"),
    "虾": ("虾", "虾仁", "对虾", "基围虾", "虾皮", "小龙虾"),
    "蟹": ("蟹", "螃蟹", "蟹肉", "蟹黄"),
    "海鲜": ("海鲜", "海产品"),
    "贝类": ("贝类", "蛤蜊", "扇贝", "生蚝", "牡蛎", "花甲"),
    "鱼": ("鱼", "鱼类", "鲈鱼", "三文鱼", "带鱼", "鳕鱼"),
    "牛奶": ("牛奶", "乳制品", "奶制品", "奶粉", "奶酪", "芝士", "黄油"),
    "鸡蛋": ("鸡蛋", "蛋类", "蛋清", "蛋黄", "鸡蛋白"),
    "大豆": ("大豆", "黄豆", "豆制品", "豆浆", "豆腐", "豆干"),
    "小麦": ("小麦", "麸质", "面筋", "面粉", "麦麸"),
    "芒果": ("芒果",),
    "芝麻": ("芝麻", "芝麻酱"),
}

# 非过敏原类的忌口食材/品类（用户原话会按这里的词归一）。
_RESTRICTION_VOCAB: tuple[str, ...] = (
    "香菜", "葱", "姜", "蒜", "辣椒", "辣", "芹菜", "苦瓜", "韭菜", "洋葱",
    "羊肉", "牛肉", "猪肉", "肥肉", "五花肉", "内脏", "猪肝", "动物内脏",
    "海鲜", "生冷", "辛辣", "油腻", "油炸", "油炸食品", "甜食", "甜", "糖",
    "主食", "米饭", "面食", "面条", "糯米", "乳糖", "酒精", "咖啡",
)
_RESTRICTION_CANON = {
    "辣": "辛辣", "辛辣": "辛辣", "糖": "甜食", "甜": "甜食",
    "油炸": "油炸食品", "油腻": "油腻", "面食": "面食", "面条": "面食",
    "猪肝": "内脏", "动物内脏": "内脏", "内脏": "内脏",
}

_CLAUSE_SPLIT_RE = re.compile(r"[，,。；;！!？?]+")
_NO_EAT_RE = re.compile(
    r"(?:不吃|不能吃|吃不了|不碰|不要放|别放|忌口|忌)"
    r"([\u4e00-\u9fa5A-Za-z、，,和与及\s]{1,24})"
)
# 「不吃太多」「不吃晚饭」这类时间是习惯，不是忌口。
_SKIP_WORDS = (
    "太", "尽量", "晚饭", "早饭", "午餐", "晚餐", "夜宵", "一顿", "这个", "这样",
    "药", "医生", "什么", "东西",
)


def _split_terms(segment: str) -> list[str]:
    parts = re.split(r"[、，,和与及以及\s]+", segment or "")
    terms: list[str] = []
    for part in parts:
        text = part.strip("。！!？?；;：:的 ")
        if not text or len(text) > 8:
            continue
        if any(word in text for word in _SKIP_WORDS):
            continue
        if text not in terms:
            terms.append(text)
    return terms


def _match_allergens(text: str) -> list[str]:
    return [
        canon for canon, words in _ALLERGEN_CANON.items()
        if any(word in text for word in words)
    ]


def _match_restriction(text: str) -> str | None:
    for word in sorted(_RESTRICTION_VOCAB, key=len, reverse=True):
        if word in text:
            return _RESTRICTION_CANON.get(word, word)
    return None


def detect_diet_mentions(text: str) -> tuple[list[str], list[str]]:
    """返回 (过敏原, 忌口)；都为空表示这句话没有明确的忌口/过敏信息。"""
    message = str(text or "")
    allergens: list[str] = []
    restrictions: list[str] = []
    for match in re.finditer("过敏", message):
        # 只看「过敏」前面这一小句，避免把上一句的食材算成过敏原。
        clause = _CLAUSE_SPLIT_RE.split(message[: match.start()])[-1]
        for canon in _match_allergens(clause):
            if canon not in allergens:
                allergens.append(canon)
    for match in _NO_EAT_RE.finditer(message):
        for term in _split_terms(match.group(1)):
            if len(term) < 1:
                continue
            canons = _match_allergens(term)
            if canons:
                for canon in canons:
                    if canon not in allergens:
                        allergens.append(canon)
                continue
            restriction = _match_restriction(term)
            if restriction and restriction not in restrictions:
                restrictions.append(restriction)
    return allergens, restrictions


def apply_diet_mentions(session: Session, user: User, text: str) -> str:
    """识别并写入档案，返回给用户的确认文案；没有识别到内容时返回空串。"""
    allergens, restrictions = detect_diet_mentions(text)
    if not allergens and not restrictions:
        return ""
    record = session.get(User, user.id) if user.id else None
    if record is None:
        return ""
    added_allergens: list[str] = []
    added_restrictions: list[str] = []
    for item in allergens:
        if item not in (record.allergens or []):
            record.allergens = [*(record.allergens or []), item]
            added_allergens.append(item)
    for item in restrictions:
        if item not in (record.dietary_restrictions or []):
            record.dietary_restrictions = [*(record.dietary_restrictions or []), item]
            added_restrictions.append(item)
    if not added_allergens and not added_restrictions:
        return ""
    session.add(record)
    session.commit()
    session.refresh(record)
    user.allergens = list(record.allergens or [])
    user.dietary_restrictions = list(record.dietary_restrictions or [])
    parts: list[str] = []
    if added_allergens:
        parts.append("对" + "、".join(added_allergens) + "过敏")
    if added_restrictions:
        parts.append("不吃" + "、".join(added_restrictions))
    return "记下了：" + "，".join(parts) + "。之后推荐和餐单都会避开，你也可以在「个人主页」里修改。"
