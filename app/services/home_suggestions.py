"""首页动态建议与轮播文案（2026-12-18）。

只根据用户真实状态生成；没有状态时回落到通用问法。
页面不写死这三枚按钮，由 GET /api/chat/suggestions 提供。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import Counter
from datetime import date
from functools import partial
from typing import Any

import anyio
from sqlmodel import Session, select

from app.config import settings
from app.models import ChatMessage, Favorite, Recipe, User
from app.services.ai_usage import (
    record_ai_usage_async,
    release_ai_reservation_async,
    reserve_ai_token_budget,
)
from app.services.fitness import GOAL_LABELS, selected_fitness_goals
from app.services.llm import LLMClient, LLMError, LLMNotConfigured


def _item(
    item_id: str,
    label: str,
    prompt: str,
    icon: str,
    *,
    topics: tuple[str, ...] = (),
    priority: int = 0,
) -> dict[str, Any]:
    """首页候选问法；topics/priority 只在服务端排序用，不返回给前端。"""
    return {
        "id": item_id,
        "label": label,
        "prompt": prompt,
        "icon": icon,
        "topics": topics,
        "priority": priority,
    }


def _public(item: dict[str, Any]) -> dict[str, str]:
    return {
        "id": str(item["id"]),
        "label": str(item["label"]),
        "prompt": str(item["prompt"]),
        "icon": str(item["icon"]),
    }


# 用户常问话题 → 关键词。首页候选问法带 topics，命中越多越靠前。
_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "快手": ("快手", "简单做", "快点", "十分钟", "省事"),
    "清淡": ("清淡", "少油", "少盐", "不辣", "养胃"),
    "高蛋白": ("高蛋白", "蛋白质", "增肌"),
    "减脂": ("减脂", "减肥", "瘦身", "掉秤"),
    "早餐": ("早餐", "早饭", "早上吃"),
    "带饭": ("带饭", "便当", "午餐", "上班吃"),
    "汤": ("汤", "煲"),
    "家常": ("家常", "家里做", "全家"),
    "控糖": ("控糖", "血糖", "糖尿病"),
    "蔬菜": ("蔬菜", "青菜", "素菜", "绿叶"),
    "均衡": ("均衡", "营养", "搭配"),
    "一周": ("一周", "周餐", "菜单", "排餐"),
    "省钱": ("便宜", "省钱", "实惠", "省钱"),
}
_QUESTION_MARKERS = ("吃什么", "怎么吃", "推荐", "能吃什么", "适合", "配")


def _recent_user_messages(session: Session, user_id: int, limit: int = 120) -> list[str]:
    if not user_id:
        return []
    rows = session.exec(
        select(ChatMessage.content)
        .where(ChatMessage.user_id == user_id, ChatMessage.role == "user")
        .order_by(ChatMessage.id.desc())
        .limit(limit)
    ).all()
    return [str(row) for row in rows if str(row or "").strip()]


def _frequent_topics(session: Session, user_id: int) -> Counter[str]:
    counter: Counter[str] = Counter()
    for text in _recent_user_messages(session, user_id):
        for topic, words in _TOPIC_KEYWORDS.items():
            if any(word in text for word in words):
                counter[topic] += 1
    return counter


def _frequent_questions(session: Session, user_id: int, limit: int = 2) -> list[tuple[str, int]]:
    """用户在聊天里反复问过的短问题（至少两次），用于把同一问法放回首页。"""
    counter: Counter[str] = Counter()
    for raw in _recent_user_messages(session, user_id):
        text = " ".join(raw.replace("？", "?").split()).strip("?？。！!，, ")
        if not 4 <= len(text) <= 40:
            continue
        if not any(marker in text for marker in _QUESTION_MARKERS):
            continue
        counter[text] += 1
    return [(text, count) for text, count in counter.most_common(limit) if count >= 2]


def _short_label(text: str, limit: int = 12) -> str:
    cleaned = text.rstrip("？?。！!，, ")
    return cleaned[:limit] if len(cleaned) > limit else cleaned


def _pick(
    pool: list[dict[str, Any]],
    *,
    day_index: int,
    topics: Counter[str],
    count: int = 3,
) -> list[dict[str, Any]]:
    """常问话题优先，其余按日期轮换，保证每天看到的顺序会变、同一天内稳定。"""
    ranked: list[tuple[int, int, int, int, dict[str, Any]]] = []
    size = max(1, len(pool))
    for index, item in enumerate(pool):
        boost = sum(topics.get(topic, 0) for topic in item.get("topics", ()))
        rotation = (day_index + index) % size
        ranked.append((-boost, -int(item.get("priority", 0)), rotation, index, item))
    ranked.sort(key=lambda row: row[:4])
    return [row[4] for row in ranked[:count]]


def build_home_suggestions(
    session: Session, user: User, *, today: date | None = None
) -> dict[str, Any]:
    current_day = today or date.today()
    day_index = current_day.toordinal()
    user_id = user.id or 0
    favorite_count = len(
        session.exec(select(Favorite).where(Favorite.user_id == user_id)).all()
    )
    direction = getattr(user, "profile_direction", "healthy") or "healthy"
    goal = getattr(user, "goal", None) or ""
    goal_label = GOAL_LABELS.get(goal, "") if direction == "fitness" and selected_fitness_goals(user) else ""
    protein_target = getattr(user, "protein_target_g", None) or 0
    topics = _frequent_topics(session, user_id)
    frequent = _frequent_questions(session, user_id)

    today_pool: list[dict[str, Any]] = []
    for index, (question, count) in enumerate(frequent):
        today_pool.append(_item(
            f"frequent-{index + 1}",
            _short_label(question),
            question,
            "bowl",
            priority=count + 3,
        ))
    if favorite_count:
        today_pool.append(_item(
            "today-favorite", "按收藏来一道", "按我的收藏口味推荐一道菜", "bowl", priority=2
        ))

    protein_terms = ("蛋白", "增肌", "训练", "增肌餐")
    if direction == "fitness":
        today_pool.extend([
            _item("today-fit-after", "练完吃什么", "今天练完了，推荐 3 道补蛋白的菜", "leaf", topics=protein_terms),
            _item("today-fit-high", "高蛋白一餐", "推荐 3 道高蛋白的菜", "leaf", topics=("高蛋白", "蛋白")),
            _item("today-fit-pre", "练前吃点啥", "练前想吃点简单的，推荐 3 道快手菜", "bowl", topics=("快手",)),
            _item("today-quick", "来道快手菜", "推荐 3 道 15 分钟能做完的快手菜", "bowl", topics=("快手",)),
        ])
    elif direction == "medical":
        today_pool.extend([
            _item("today-med-light", "清淡少油", "我想吃清淡少油的，推荐 3 道菜", "leaf", topics=("清淡", "少油")),
            _item("today-med-soft", "好消化的菜", "推荐 3 道好消化、做法简单的菜", "leaf", topics=("好消化",)),
            _item("today-med-soup", "清淡的汤", "推荐 3 道清淡少油的家常汤", "bowl", topics=("汤",)),
            _item("today-med-veg", "多吃点蔬菜", "推荐几道蔬菜多、少油少盐的菜", "leaf", topics=("蔬菜",)),
        ])
    else:
        today_pool.extend([
            _item("today-quick", "来道快手菜", "推荐 3 道 15 分钟能做完的快手菜", "bowl", topics=("快手",)),
            _item("today-default", "今天吃什么", "今天吃什么？推荐 3 道菜", "bowl"),
            _item("today-light", "想吃清淡点", "今天想吃清淡一点，推荐 3 道菜", "leaf", topics=("清淡", "控糖")),
            _item("today-protein", "高蛋白一餐", "推荐 3 道高蛋白的菜", "leaf", topics=("高蛋白",)),
            _item("today-lunch", "带饭吃什么", "帮我推荐 3 道适合带饭的菜", "bowl", topics=("带饭",)),
            _item("today-soup", "来碗热汤", "推荐 3 道家常汤", "bowl", topics=("汤",)),
            _item("today-family", "全家都能吃", "推荐 3 道全家都能吃的家常菜", "bowl", topics=("家常",)),
        ])

    nutrition_pool: list[dict[str, Any]] = []
    if goal_label:
        nutrition_pool.append(_item(
            "nutrition-goal",
            f"{goal_label}怎么吃",
            f"我在{goal_label}，帮我看看今天怎么吃",
            "leaf",
            priority=2,
        ))
    elif direction == "medical":
        nutrition_pool.append(_item(
            "nutrition-medical",
            "清淡怎么吃",
            "我想吃得清淡一点，有什么推荐？",
            "leaf",
            priority=2,
        ))
    if direction == "fitness":
        nutrition_pool.extend([
            _item("nutrition-fit-protein", "蛋白质够不够", "帮我看看今天的蛋白质够不够", "leaf", topics=protein_terms),
            _item("nutrition-fit-recover", "练后怎么补", "练完想补充一下，怎么吃比较好？", "leaf", topics=protein_terms),
            _item("nutrition-fit-day", "训练日怎么吃", "训练日三餐怎么安排更合适？", "leaf", topics=protein_terms),
        ])
    elif direction == "medical":
        nutrition_pool.extend([
            _item("nutrition-med-sugar", "控糖怎么吃", "血糖要控制，三餐怎么搭配更稳妥？", "leaf", topics=("控糖",)),
            _item("nutrition-med-salt", "少盐怎么吃", "想少放点盐，做菜有什么办法？", "leaf", topics=("少盐", "清淡")),
            _item("nutrition-med-care", "饮食要注意什么", "按我的情况，日常饮食要注意什么？", "leaf"),
        ])
    else:
        nutrition_pool.extend([
            _item("nutrition-default", "营养建议", "帮我看看今天的营养情况", "leaf"),
            _item("nutrition-balance", "怎么吃更均衡", "今天怎么吃更均衡？", "leaf", topics=("均衡",)),
            _item("nutrition-sugar", "控糖怎么吃", "我想控糖，三餐怎么搭配？", "leaf", topics=("控糖",)),
            _item("nutrition-veg", "多吃点蔬菜", "推荐几道蔬菜多、做法简单的菜", "leaf", topics=("蔬菜",)),
        ])

    if direction == "fitness":
        new_dish_pool = [
            _item("new-dish", "来道新菜", "给我推荐一道适合我的新菜", "bowl"),
            _item("new-dish-fit-protein", "换道高蛋白", "换一道我没试过的高蛋白菜", "bowl", topics=protein_terms),
            _item("new-dish-fit-cheap", "便宜又补蛋白", "推荐几道便宜又能补蛋白的家常菜", "bowl", topics=("省钱",)),
        ]
    elif direction == "medical":
        new_dish_pool = [
            _item("new-dish", "来道新菜", "给我推荐一道适合我的新菜", "bowl"),
            _item("new-dish-med-light", "换道清淡的", "换一道清淡少油、好消化的菜", "leaf", topics=("清淡",)),
            _item("new-dish-med-veg", "蔬菜多一点", "推荐几道蔬菜多、做法简单的菜", "leaf", topics=("蔬菜",)),
        ]
    else:
        new_dish_pool = [
            _item("new-dish", "来道新菜", "给我推荐一道适合我的新菜", "bowl"),
            _item("new-dish-flavor", "换个新口味", "推荐一道我还没试过的新口味菜", "bowl"),
            _item("new-dish-cheap", "便宜又好吃", "推荐几道便宜又好吃的家常菜", "bowl", topics=("省钱",)),
        ]

    plan_main_pool: list[dict[str, Any]] = []
    if goal_label:
        plan_main_pool.append(_item(
            "plan-goal",
            f"按{goal_label}排三餐",
            f"帮我按{goal_label}目标安排今天的健康饮食计划",
            "bowl",
            priority=2,
        ))
    if direction == "fitness":
        plan_main_pool.extend([
            _item("plan-fit-train", "配训练日三餐", "按我的训练安排今天的三餐", "bowl", topics=protein_terms),
            _item("plan-main", "安排今天的三餐", "帮我安排今天的健康饮食计划", "bowl"),
            _item("plan-week", "排一周菜单", "帮我排一周的家常菜单，注意营养均衡", "bookmark", topics=("一周",)),
        ])
    elif direction == "medical":
        plan_main_pool.extend([
            _item("plan-med-light", "一日清淡食谱", "帮我配一天少油少盐的三餐", "leaf", topics=("清淡", "少盐")),
            _item("plan-main", "安排今天的三餐", "帮我安排今天的清淡饮食计划", "bowl"),
            _item("plan-week", "排一周菜单", "帮我排一周的家常菜单，注意营养均衡", "bookmark", topics=("一周",)),
        ])
    else:
        plan_main_pool.extend([
            _item("plan-main", "安排今天的三餐", "帮我安排今天的健康饮食计划", "bowl"),
            _item("plan-week", "排一周菜单", "帮我排一周的家常菜单，注意营养均衡", "bookmark", topics=("一周",)),
            _item("plan-balance", "今天怎么配餐", "今天三餐怎么搭配更均衡？", "bowl", topics=("均衡",)),
        ])

    if direction == "fitness":
        plan_light_pool = [
            _item("plan-light", "减脂怎么吃", "我在减脂，帮我配今天的餐", "leaf", topics=("减脂",), priority=1),
            _item("plan-fit-refuel", "练后加餐", "练后加餐吃什么比较合适？", "leaf", topics=protein_terms),
            _item("plan-breakfast", "早餐吃什么", "早餐吃什么好？推荐几样简单的", "leaf", topics=("早餐",)),
        ]
    elif direction == "medical":
        plan_light_pool = [
            _item("plan-med-soft", "软烂好消化", "帮我配一天好消化的三餐", "leaf", topics=("好消化",), priority=1),
            _item("plan-light-oil", "少油少盐怎么吃", "帮我配一天少油少盐的餐", "leaf", topics=("清淡",)),
            _item("plan-breakfast", "早餐吃什么", "早餐吃什么好？推荐几样简单的", "leaf", topics=("早餐",)),
        ]
    else:
        plan_light_pool = [
            _item("plan-light", "减脂怎么吃", "我在减脂，帮我配今天的餐", "leaf", topics=("减脂",), priority=1),
            _item("plan-light-oil", "少油少盐怎么吃", "帮我配一天少油少盐的餐", "leaf", topics=("清淡",)),
            _item("plan-breakfast", "早餐吃什么", "早餐吃什么好？推荐几样简单的", "leaf", topics=("早餐",)),
        ]

    plan_shopping_pool = [
        _item("plan-shopping", "列采购清单", "帮我列出采购清单和搭配建议", "bookmark", priority=1),
        _item("plan-buy-week", "这周买什么", "帮我列出这周的采购清单", "bookmark", topics=("一周",)),
        _item("plan-buy-cheap", "省钱怎么买", "帮我列一份便宜又营养的采购清单", "bookmark", topics=("省钱",)),
    ]

    suggestions = _pick(today_pool, day_index=day_index, topics=topics, count=1)
    suggestions += _pick(nutrition_pool, day_index=day_index, topics=topics, count=1)
    suggestions += _pick(new_dish_pool, day_index=day_index, topics=topics, count=1)
    plan_suggestions = (
        _pick(plan_main_pool, day_index=day_index, topics=topics, count=1)
        + _pick(plan_light_pool, day_index=day_index, topics=topics, count=1)
        + _pick(plan_shopping_pool, day_index=day_index, topics=topics, count=1)
    )

    copy: list[str] = []
    if favorite_count:
        copy.append(f"你收藏了 {favorite_count} 道菜，今天要不要从收藏里挑一道？")
    if goal_label:
        copy.append(f"{goal_label}阶段，三餐别忘了蛋白质和蔬菜。")
    if protein_target:
        copy.append(f"今天的蛋白质参考是 {protein_target} g，分到三餐里会更轻松。")
    if direction == "medical":
        copy.append("医疗健康模式下只给通用饮食参考，具体请遵医嘱。")
    copy.append("告诉我想吃什么、手边有什么，或者今天的目标，我来帮你收窄选择。")
    copy.append("每一餐都算数，不用一次就想得很完美。")

    return {
        "suggestions": [_public(item) for item in suggestions],
        "plan_suggestions": [_public(item) for item in plan_suggestions],
        "rotating_copy": copy[:4],
        "context": {
            "favorite_count": favorite_count,
            "goal_label": goal_label,
            "profile_direction": direction,
        },
        "frequent_questions": [text for text, _count in frequent],
    }


logger = logging.getLogger(__name__)
_SUGGESTION_CACHE: dict[tuple[int, int], tuple[str, float, dict[str, Any]]] = {}
_REFRESHING: set[tuple[int, int]] = set()
_REFRESH_TASKS: set[asyncio.Task[Any]] = set()
_CACHE_SECONDS = 300
_ALLOWED_ICONS = {"bowl", "leaf", "bookmark"}


def _schedule_home_suggestions_refresh(bind: Any, user_id: int) -> None:
    """立即返回规则版，后台再生成模型版并写入缓存；同一用户同时只跑一个刷新。"""
    key = (id(bind), user_id)
    if key in _REFRESHING:
        return
    _REFRESHING.add(key)

    async def _refresh() -> None:
        try:
            with Session(bind) as worker_session:
                user = worker_session.get(User, user_id)
                if user is not None:
                    await build_home_suggestions_ai(
                        worker_session, user, _background=True
                    )
        except Exception:  # noqa: BLE001 - 首页刷新失败不能影响已返回的页面
            logger.exception("home suggestions background refresh failed")
        finally:
            _REFRESHING.discard(key)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _REFRESHING.discard(key)
        return
    task = loop.create_task(_refresh())
    _REFRESH_TASKS.add(task)
    task.add_done_callback(_REFRESH_TASKS.discard)


def _clean_text(value: Any, limit: int) -> str:
    text = str(value or "").replace("**", "").replace("*", "").replace("`", "").strip()
    text = " ".join(text.split())
    return text[:limit]


def _personal_context(session: Session, user: User) -> dict[str, Any]:
    """只把生成首页问法需要的最少资料交给模型；不发送账号、密码、聊天历史。"""
    uid = user.id or 0
    favorite_ids = list(session.exec(
        select(Favorite.recipe_id).where(Favorite.user_id == uid).limit(6)
    ).all())
    favorites = list(session.exec(
        select(Recipe.title).where(Recipe.id.in_(favorite_ids))  # type: ignore[union-attr]
    ).all()) if favorite_ids else []
    goals = [GOAL_LABELS[g] for g in (getattr(user, "fitness_goals", None) or []) if g in GOAL_LABELS]
    direction = getattr(user, "profile_direction", "healthy") or "healthy"
    return {
        "today": date.today().isoformat(),
        "direction": {"fitness": "健身", "healthy": "爱吃", "medical": "医疗健康"}.get(direction, "爱吃"),
        "fitness_goals": goals,
        "primary_goal": GOAL_LABELS.get(getattr(user, "goal", "") or "", "") if goals else "",
        "taste_prefs": list(getattr(user, "taste_prefs", None) or [])[:8],
        "dietary_restrictions": list(getattr(user, "dietary_restrictions", None) or [])[:8],
        "allergens": list(getattr(user, "allergens", None) or [])[:8],
        "favorite_titles": favorites,
        "calorie_target_kcal": getattr(user, "daily_calorie_target", None),
        "protein_target_g": getattr(user, "protein_target_g", None),
        "frequent_questions": [text for text, _count in _frequent_questions(session, uid)],
        "frequent_topics": [topic for topic, count in _frequent_topics(session, uid).most_common(4) if count],
    }


def _parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(cleaned[start:end + 1])
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _apply_ai_suggestions(base: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """只采用可校验的短文案；结构不对或太少时保留原有规则版。"""
    result = json.loads(json.dumps(base, ensure_ascii=False))
    if isinstance(data.get("suggestions"), list) and len(data["suggestions"]) >= 3:
        items = []
        for index, item in enumerate(data["suggestions"][:3]):
            if not isinstance(item, dict):
                return base
            label, prompt = _clean_text(item.get("label"), 18), _clean_text(item.get("prompt"), 80)
            if not label or not prompt:
                return base
            icon = item.get("icon") if item.get("icon") in _ALLOWED_ICONS else base["suggestions"][index]["icon"]
            items.append({"id": f"ai-chat-{index}", "label": label, "prompt": prompt, "icon": icon})
        result["suggestions"] = items
    if isinstance(data.get("plan_suggestions"), list) and len(data["plan_suggestions"]) >= 3:
        items = []
        for index, item in enumerate(data["plan_suggestions"][:3]):
            if not isinstance(item, dict):
                return base
            label, prompt = _clean_text(item.get("label"), 18), _clean_text(item.get("prompt"), 80)
            if not label or not prompt:
                return base
            icon = item.get("icon") if item.get("icon") in _ALLOWED_ICONS else base["plan_suggestions"][index]["icon"]
            items.append({"id": f"ai-plan-{index}", "label": label, "prompt": prompt, "icon": icon})
        result["plan_suggestions"] = items
    copies = [_clean_text(line, 80) for line in (data.get("rotating_copy") or []) if isinstance(line, str)]
    copies = [line for line in copies if line]
    if len(copies) >= 2:
        result["rotating_copy"] = copies[:4]
    broadcast = _clean_text(data.get("broadcast"), 120)
    result["broadcast"] = broadcast or (result["rotating_copy"][0] if result["rotating_copy"] else "")
    result["ai_generated"] = True
    result["context"] = {**base.get("context", {}), "suggestions_source": "llm"}
    return result


async def build_home_suggestions_ai(
    session: Session,
    user: User,
    *,
    client: LLMClient | None = None,
    _background: bool = False,
) -> dict[str, Any]:
    """规则版是保底；有模型且开关开时，用模型按用户饮食偏好重写问法/轮播/播报。"""
    base = build_home_suggestions(session, user)
    if not settings.home_suggestions_ai_enabled or not settings.has_llm_key:
        return base
    context = _personal_context(session, user)
    fingerprint = hashlib.sha256(json.dumps(context, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    cache_key = (id(session.get_bind()), int(user.id or 0))
    cached = _SUGGESTION_CACHE.get(cache_key)
    if cached and cached[0] == fingerprint and time.monotonic() - cached[1] < _CACHE_SECONDS:
        return cached[2]
    if (
        client is None
        and settings.home_suggestions_fast_path
        and not _background
    ):
        _schedule_home_suggestions_refresh(session.get_bind(), int(user.id or 0))
        return base

    bind = session.get_bind()
    user_id = user.id or 0
    reservation_id = None
    try:
        quota = await anyio.to_thread.run_sync(partial(reserve_ai_token_budget, bind, user_id))
        reservation_id = quota.get("reservation_id") if isinstance(quota, dict) else None
    except Exception:  # 配额不足时仍让首页有规则版可用
        logger.info("home suggestions skipped: ai quota unavailable")
        return base

    llm = client or LLMClient(timeout=settings.home_suggestions_ai_timeout_seconds)
    owns_client = client is None
    prompt = (
        "你是好好吃饭的首页导览编辑。根据下面真实用户资料，改写首页的 3 个快捷问法、"
        "3 个计划快捷问法和 2–4 句轮播文案，并给一句可朗读的播报文案。\n"
        "只返回严格 JSON：{\"suggestions\":[{\"label\":\"中文短标签，不超过12字\",\"prompt\":\"用户点后发送的完整中文问题\",\"icon\":\"bowl|leaf|bookmark\"}],"
        "\"plan_suggestions\":[...同样三项...],\"rotating_copy\":[\"温暖、具体、不超过36字\"],\"broadcast\":\"不超过50字的语音播报\"}。\n"
        "所有文案必须中文、纯文本、不用 Markdown 星号、不用英文内部字段名/枚举/工具名。"
        "问法要贴合当前模式（direction 字段）：健身偏训练安排与蛋白质，爱吃偏口味与家常菜，"
        "医疗健康偏清淡少油、控糖少盐，且只给通用饮食参考。"
        "不得编造用户没有的收藏、目标或营养数字。"
        "frequent_questions 是用户近期反复问的问题：有就把第一项改写成它，其余两项每天换着问法。"
        "frequent_topics 是用户常聊的话题：优先围绕这些话题出问法。"
        "可以引用用户真实有偏好口味/忌口/目标；不要给诊断或疗效承诺。\n"
        f"用户资料：{json.dumps(context, ensure_ascii=False)}"
    )
    try:
        completion_options: dict[str, Any] = {"temperature": 0.7, "max_tokens": 1800}
        if str(getattr(llm, "model", "")).startswith("doubao-"):
            # 首页建议只是短文案改写，不需要旗舰模型的深度思考延迟。
            completion_options["reasoning_effort"] = "low"
        text = await asyncio.wait_for(
            llm.complete([
                {"role": "system", "content": "只输出 JSON 对象，不要解释，不要 Markdown 代码块。"},
                {"role": "user", "content": prompt},
            ], **completion_options),
            timeout=settings.home_suggestions_ai_timeout_seconds,
        )
        parsed = _parse_json_object(text)
        await record_ai_usage_async(
            bind, user_id=user_id, operation="home_suggestions",
            model=str(getattr(llm, "model", "unknown")), usage=getattr(llm, "last_usage", None),
        )
        if not parsed:
            logger.info("home suggestions LLM returned no valid JSON; using rule fallback")
            return base
        result = _apply_ai_suggestions(base, parsed)
        _SUGGESTION_CACHE[cache_key] = (fingerprint, time.monotonic(), result)
        return result
    except (TimeoutError, LLMError, LLMNotConfigured, OSError, ValueError):
        logger.info("home suggestions fell back to rule version")
        return base
    except Exception:  # noqa: BLE001
        logger.exception("home suggestions failed; using rule fallback")
        return base
    finally:
        await release_ai_reservation_async(bind, reservation_id)
        if owns_client:
            try:
                await llm.aclose()
            except Exception:  # noqa: BLE001
                pass
