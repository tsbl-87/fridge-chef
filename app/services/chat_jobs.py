"""聊天后台任务：让回复生成脱离 HTTP 连接。

旧实现把 agent 生成直接写在 StreamingResponse 的生成器里，浏览器切页/刷新会
取消该生成器，答案也就丢了。这里把生成放进独立的 asyncio 任务，并把产出的
SSE 事件块记录下来；HTTP 流只负责「订阅」事件日志，断开不影响生成。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session

from app.models import ChatMessage, Conversation
from app.services import conversations as conversation_service
from app.services.agent import run_agent
from app.services.ai_usage import release_ai_reservation_async

logger = logging.getLogger(__name__)

JOB_TTL_SECONDS = 30 * 60
MAX_JOBS = 200
SUBSCRIBE_POLL_SECONDS = 15.0
DONE_BLOCK = "data: [DONE]\n\n"
KEEPALIVE_BLOCK = ": keep-alive\n\n"


def sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _recipe_actions(items: Any) -> list[dict[str, Any]]:
    """把推荐结果统一成前端按钮需要的 {id, title}，只接受可跳转的本地菜谱。"""
    if not isinstance(items, list):
        return []
    actions: list[dict[str, Any]] = []
    seen: set[int] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        recipe = item.get("recipe") if isinstance(item.get("recipe"), dict) else item
        raw_id = recipe.get("id", recipe.get("recipe_id", item.get("recipe_id")))
        title = str(recipe.get("title") or item.get("title") or "").strip()[:80]
        if isinstance(raw_id, bool) or raw_id is None:
            continue
        try:
            recipe_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if recipe_id <= 0 or recipe_id in seen:
            continue
        seen.add(recipe_id)
        actions.append({"id": recipe_id, "title": title or f"菜谱 {recipe_id}"})
        if len(actions) >= 8:
            break
    return actions


@dataclass
class ChatJob:
    job_id: str
    user_id: int
    conversation_id: int
    message: str
    status: str = "running"  # running | done | error
    events: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    notify: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = field(default=None, repr=False)

    @property
    def cursor(self) -> int:
        return len(self.events)

    def publish(self, block: str) -> None:
        self.events.append(block)
        self.updated_at = time.time()
        self.notify.set()

    def finish(self, status: str) -> None:
        self.status = status
        self.updated_at = time.time()
        self.notify.set()

    def out(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "conversation_id": self.conversation_id,
            "message": self.message,
            "status": self.status,
            "cursor": self.cursor,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


_JOBS: dict[str, ChatJob] = {}


def _prune() -> None:
    """只清理已完成且过期/超量的任务，运行中的任务绝不取消。"""
    now = time.time()
    stale = [
        job_id
        for job_id, job in _JOBS.items()
        if job.status != "running" and now - job.updated_at > JOB_TTL_SECONDS
    ]
    for job_id in stale:
        _JOBS.pop(job_id, None)
    if len(_JOBS) <= MAX_JOBS:
        return
    finished = sorted(
        (job for job in _JOBS.values() if job.status != "running"),
        key=lambda job: job.updated_at,
    )
    for job in finished[: len(_JOBS) - MAX_JOBS]:
        _JOBS.pop(job.job_id, None)


def get_job(job_id: str, user_id: int) -> ChatJob | None:
    job = _JOBS.get(job_id)
    if job is None or job.user_id != user_id:
        return None
    return job


def list_jobs(user_id: int, conversation_id: int | None = None) -> list[dict[str, Any]]:
    _prune()
    return [
        job.out()
        for job in sorted(_JOBS.values(), key=lambda item: item.created_at)
        if job.user_id == user_id
        and (conversation_id is None or job.conversation_id == conversation_id)
    ]


async def subscribe(job: ChatJob, from_index: int = 0) -> AsyncIterator[str]:
    """从 from_index 起回放事件日志，再持续等待新事件；断线可带 cursor 重连。"""
    index = max(0, from_index)
    while True:
        while index < job.cursor:
            yield job.events[index]
            index += 1
        if job.status != "running":
            return
        # 同步代码段内 clear，不会与 publish 交错（单事件循环）。
        job.notify.clear()
        try:
            await asyncio.wait_for(job.notify.wait(), timeout=SUBSCRIBE_POLL_SECONDS)
        except TimeoutError:
            yield KEEPALIVE_BLOCK


async def _run_job(
    job: ChatJob,
    *,
    user_snapshot: Any,
    bind: Any,
    history: list[dict[str, str]],
    memory_block: str,
    reservation_id: int | None,
    tool_summary: Callable[[str, Any], str],
) -> None:
    assistant_parts: list[str] = []
    tools_used: list[str] = []
    recommendations: list[dict[str, Any]] = []

    def remember_recommendations(items: Any) -> None:
        known = {item["id"] for item in recommendations}
        for item in _recipe_actions(items):
            if item["id"] in known:
                continue
            recommendations.append(item)
            known.add(item["id"])
            if len(recommendations) >= 8:
                break

    try:
        with Session(bind) as db:
            conv = db.get(Conversation, job.conversation_id)
            if conv is not None:
                conversation_service.maybe_set_auto_title(db, conv, job.message)
                conversation_service.touch_conversation(conv)
                db.add(conv)
            db.add(ChatMessage(
                user_id=job.user_id,
                conversation_id=job.conversation_id,
                role="user",
                content=job.message,
            ))
            db.commit()

            async for event in run_agent(
                job.message,
                current_user=user_snapshot,
                session=db,
                history=history,
                memory_block=memory_block,
            ):
                kind = event.get("type")
                if kind == "text":
                    piece = event.get("text") or ""
                    if piece:
                        assistant_parts.append(piece)
                        job.publish(sse({"type": "delta", "content": piece}))
                elif kind == "reasoning":
                    piece = event.get("text") or ""
                    if piece:
                        job.publish(sse({"type": "reasoning", "content": piece}))
                elif kind == "tool_call":
                    name = event.get("name") or ""
                    tools_used.append(name)
                    result = event.get("result")
                    if isinstance(result, dict):
                        remember_recommendations(result.get("recommendations"))
                    job.publish(sse({
                        "type": "tool_call",
                        "name": name,
                        "args": event.get("arguments") or {},
                        "duration_ms": event.get("duration_ms"),
                        "summary": tool_summary(name, event.get("result")),
                    }))
                elif kind == "done":
                    remember_recommendations(event.get("recommendations"))
                    final_content = "".join(assistant_parts)
                    meal_plan = event.get("meal_plan")
                    if meal_plan and not final_content.strip():
                        final_content = "已为你生成餐单，详情见下方卡片。"
                    is_fallback = event.get("finish_reason") == "fallback"
                    engine = event.get("engine") or ("rule" if is_fallback else "llm")
                    if is_fallback and engine == "rule":
                        job.publish(sse({
                            "type": "error",
                            "message": "AI 服务暂时不可用，已使用本地推荐",
                        }))
                    elif is_fallback and engine == "web":
                        job.publish(sse({
                            "type": "error",
                            "message": "模型暂时不可用，已自动联网搜索",
                        }))
                    assistant_message_id = None
                    if final_content:
                        assistant_message = ChatMessage(
                            user_id=job.user_id,
                            conversation_id=job.conversation_id,
                            role="assistant",
                            content=final_content,
                            meal_plan=meal_plan,
                            recommendations=recommendations or None,
                        )
                        db.add(assistant_message)
                        conv = db.get(Conversation, job.conversation_id)
                        if conv is not None:
                            conversation_service.touch_conversation(conv)
                            db.add(conv)
                        db.commit()
                        db.refresh(assistant_message)
                        assistant_message_id = assistant_message.id
                    conv = db.get(Conversation, job.conversation_id)
                    job.publish(sse({
                        "type": "final",
                        "content": final_content,
                        "tools_used": tools_used,
                        "engine": engine,
                        "message_id": assistant_message_id,
                        "conversation_id": job.conversation_id,
                        "conversation_title": conv.title if conv is not None else "新对话",
                        "meal_plan": meal_plan,
                        "recommendations": recommendations,
                    }))
                    job.publish(DONE_BLOCK)
                    job.finish("done")
                    return

            job.publish(sse({"type": "error", "message": "聊天服务没有返回最终结果，请重试"}))
            job.publish(DONE_BLOCK)
            job.finish("error")
    except Exception:
        logger.exception("background chat job failed job=%s", job.job_id)
        if assistant_parts:
            try:
                with Session(bind) as db:
                    db.add(ChatMessage(
                        user_id=job.user_id,
                        conversation_id=job.conversation_id,
                        role="assistant",
                        content="".join(assistant_parts),
                    ))
                    conv = db.get(Conversation, job.conversation_id)
                    if conv is not None:
                        conversation_service.touch_conversation(conv)
                        db.add(conv)
                    db.commit()
            except Exception:  # noqa: BLE001
                pass
        job.publish(sse({"type": "error", "message": "聊天服务暂时不可用，请稍后再试"}))
        job.publish(DONE_BLOCK)
        job.finish("error")
    finally:
        await release_ai_reservation_async(bind, reservation_id)


def start_job(
    *,
    user_id: int,
    conversation_id: int,
    message: str,
    user_snapshot: Any,
    bind: Any,
    history: list[dict[str, str]],
    memory_block: str,
    reservation_id: int | None,
    tool_summary: Callable[[str, Any], str],
) -> ChatJob:
    _prune()
    job = ChatJob(
        job_id=uuid.uuid4().hex,
        user_id=user_id,
        conversation_id=conversation_id,
        message=message,
    )
    _JOBS[job.job_id] = job
    job.task = asyncio.create_task(_run_job(
        job,
        user_snapshot=user_snapshot,
        bind=bind,
        history=history,
        memory_block=memory_block,
        reservation_id=reservation_id,
        tool_summary=tool_summary,
    ))
    return job
