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
from functools import partial
from typing import Any

import anyio
from sqlmodel import Session, select

from app.config import settings
from app.models import Favorite, Recipe, User
from app.services.ai_usage import (
    record_ai_usage_async,
    release_ai_reservation_async,
    reserve_ai_token_budget,
)
from app.services.fitness import GOAL_LABELS, selected_fitness_goals
from app.services.llm import LLMClient, LLMError, LLMNotConfigured


def _item(item_id: str, label: str, prompt: str, icon: str) -> dict[str, str]:
    return {"id": item_id, "label": label, "prompt": prompt, "icon": icon}


def build_home_suggestions(session: Session, user: User) -> dict[str, Any]:
    user_id = user.id or 0
    favorite_count = len(
        session.exec(select(Favorite).where(Favorite.user_id == user_id)).all()
    )
    direction = getattr(user, "profile_direction", "healthy") or "healthy"
    goal = getattr(user, "goal", None) or ""
    goal_label = GOAL_LABELS.get(goal, "") if direction == "fitness" and selected_fitness_goals(user) else ""
    protein_target = getattr(user, "protein_target_g", None) or 0

    if favorite_count:
        today = _item(
            "today",
            "按收藏来一道",
            "按我的收藏口味推荐一道菜",
            "bowl",
        )
    else:
        today = _item("today", "今天吃什么", "今天吃什么？推荐 3 道菜", "bowl")

    if goal_label:
        nutrition = _item(
            "nutrition",
            f"{goal_label}怎么吃",
            f"我在{goal_label}，帮我看看今天怎么吃",
            "leaf",
        )
    elif direction == "medical":
        nutrition = _item(
            "nutrition",
            "清淡怎么吃",
            "我想吃得清淡一点，有什么推荐？",
            "leaf",
        )
    else:
        nutrition = _item("nutrition", "营养建议", "帮我看看今天的营养情况", "leaf")
    new_dish = _item("new-dish", "来道新菜", "给我推荐一道适合我的新菜", "bowl")

    plan_one = _item("plan-main", "安排今天的三餐", "帮我安排今天的健康饮食计划", "bowl")
    if goal_label:
        plan_one = _item(
            "plan-main",
            f"按{goal_label}排三餐",
            f"帮我按{goal_label}目标安排今天的健康饮食计划",
            "bowl",
        )
    plan_two = _item("plan-light", "减脂怎么吃", "我在减脂，帮我配今天的餐", "leaf")
    plan_three = _item("plan-shopping", "列采购清单", "帮我列出采购清单和搭配建议", "bookmark")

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
        "suggestions": [today, nutrition, new_dish],
        "plan_suggestions": [plan_one, plan_two, plan_three],
        "rotating_copy": copy[:4],
        "context": {
            "favorite_count": favorite_count,
            "goal_label": goal_label,
            "profile_direction": direction,
        },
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
        "direction": {"fitness": "健身", "healthy": "普通", "medical": "医疗健康"}.get(direction, "普通"),
        "fitness_goals": goals,
        "primary_goal": GOAL_LABELS.get(getattr(user, "goal", "") or "", "") if goals else "",
        "taste_prefs": list(getattr(user, "taste_prefs", None) or [])[:8],
        "dietary_restrictions": list(getattr(user, "dietary_restrictions", None) or [])[:8],
        "allergens": list(getattr(user, "allergens", None) or [])[:8],
        "favorite_titles": favorites,
        "calorie_target_kcal": getattr(user, "daily_calorie_target", None),
        "protein_target_g": getattr(user, "protein_target_g", None),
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
        "你是小胜，健康饮食管家的首页导览编辑。根据下面真实用户资料，改写首页的 3 个快捷问法、"
        "3 个计划快捷问法和 2–4 句轮播文案，并给一句可朗读的播报文案。\n"
        "只返回严格 JSON：{\"suggestions\":[{\"label\":\"中文短标签，不超过12字\",\"prompt\":\"用户点后发送的完整中文问题\",\"icon\":\"bowl|leaf|bookmark\"}],"
        "\"plan_suggestions\":[...同样三项...],\"rotating_copy\":[\"温暖、具体、不超过36字\"],\"broadcast\":\"不超过50字的语音播报\"}。\n"
        "所有文案必须中文、纯文本、不用 Markdown 星号、不用英文内部字段名/枚举/工具名。"
        "不得编造用户没有的收藏、目标或营养数字。"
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
