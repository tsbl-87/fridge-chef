"""聊天接口（T-20）：POST /api/chat → SSE，可看到工具调用事件。"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, desc
from sqlmodel import Session, col, select

from app.database import get_session
from app.deps import get_current_user
from app.models import ChatMessage, Conversation, User
from app.schemas import ChatRequest, ConversationRename
from app.services import conversations as conversation_service
from app.services import user_memory
from app.services.agent import run_agent
from app.services.ai_usage import enforce_ai_quota, release_ai_reservation_async
from app.services.home_suggestions import build_home_suggestions_ai

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _tool_summary(name: str, result: Any) -> str:
    """给前端显示的一句话工具摘要（不泄漏内部细节）。"""
    if isinstance(result, dict) and result.get("error"):
        return f"出错：{str(result['error'])[:80]}"
    if name == "recommend_recipes":
        return f"返回 {result.get('count', 0)} 道菜"
    if name == "get_recipe":
        return f"已读菜谱「{result.get('title', '')}」"
    if name == "query_nutrition":
        if isinstance(result, dict) and result.get("found"):
            return "营养查询（GI/嘌呤/添加糖为本地估算，非精确值）"
        return "本地营养库没有命中"
    if name == "get_health_report":
        period = result.get("period") if isinstance(result, dict) else ""
        return {
            "day": "查看今日进度",
            "week": "查看周报",
            "month": "查看月报",
        }.get(period, "查看健康记录")
    if name == "lookup_nutrition":
        if isinstance(result, dict) and result.get("source") == "usda_fdc":
            return "营养查询（USDA FoodData Central 估算）"
        if isinstance(result, dict) and result.get("found"):
            return "营养查询（GI/嘌呤/添加糖为本地估算，非精确值）"
        return "营养库没有命中"
    if name == "web_lookup":
        return "读取网页" if isinstance(result, dict) and result.get("mode") == "page" else "联网搜索"
    if name == "get_fitness_advice":
        return "查看健身建议"
    if name == "health_rules":
        return "查看健康规则"
    if name == "manage_memory":
        return "更新长期记忆"
    if name == "add_shopping_items":
        return f"已加入购物清单 {result.get('count', 0)} 项"
    if name == "create_reminder":
        return f"已建提醒「{str(result.get('text', ''))[:24]}」"
    if name == "build_meal_plan":
        days = result.get("days") if isinstance(result, dict) else None
        if isinstance(days, list) and days:
            return f"生成 {len(days)} 天餐单"
        meals = result.get("meals") if isinstance(result, dict) else None
        if isinstance(meals, list) and meals:
            return f"生成 {len(meals)} 餐"
        return "已生成餐单"
    return "已完成"


@router.get("/suggestions", summary="首页动态快捷建议与轮播文案")
async def get_home_suggestions(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """按当前用户的收藏、目标和模式生成，不给未登录用户编造个性化建议。"""
    return await build_home_suggestions_ai(session, current_user)


def _conversation_out(conversation: Conversation) -> dict[str, Any]:
    return {
        "id": conversation.id,
        "title": conversation.title,
        "title_is_auto": conversation.title_is_auto,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
    }


@router.get("/conversations", summary="我的对话列表（按最近更新排序）")
def list_my_conversations(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = conversation_service.list_conversations(session, current_user.id or 0)
    return [_conversation_out(row) for row in rows]


@router.post("/conversations", status_code=201, summary="新建一个空对话")
def create_my_conversation(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    conversation = conversation_service.create_conversation(session, current_user.id or 0)
    return _conversation_out(conversation)


@router.patch("/conversations/{conversation_id}", summary="重命名我的对话")
def rename_my_conversation(
    conversation_id: int,
    payload: ConversationRename,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    conversation = conversation_service.owned_conversation(
        session, current_user.id or 0, conversation_id
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="对话不存在")
    conversation.title = payload.title
    conversation.title_is_auto = False
    session.add(conversation)
    session.commit()
    session.refresh(conversation)
    return _conversation_out(conversation)


@router.get("/history", response_model=list[ChatMessage], summary="我的聊天记录")
def get_chat_history(
    limit: int = Query(default=50, ge=1, le=200),
    conversation_id: int | None = Query(default=None, ge=1),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[ChatMessage]:
    user_id = current_user.id or 0
    if conversation_id is None:
        conversation = conversation_service.latest_conversation(session, user_id)
    else:
        conversation = conversation_service.owned_conversation(session, user_id, conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="对话不存在")
    if conversation is None or conversation.id is None:
        return []
    rows = session.exec(
        select(ChatMessage)
        .where(
            ChatMessage.user_id == user_id,
            ChatMessage.conversation_id == conversation.id,
        )
        .order_by(desc(col(ChatMessage.id)))
        .limit(limit)
    ).all()
    return list(reversed(rows))


@router.delete("/history", summary="清空我的聊天记录")
def clear_chat_history(
    conversation_id: int | None = Query(default=None, ge=1),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, bool]:
    user_id = current_user.id or 0
    if conversation_id is None:
        session.exec(delete(ChatMessage).where(col(ChatMessage.user_id) == user_id))
        session.exec(delete(Conversation).where(col(Conversation.user_id) == user_id))
    else:
        conversation = conversation_service.owned_conversation(session, user_id, conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="对话不存在")
        session.exec(
            delete(ChatMessage).where(
                col(ChatMessage.user_id) == user_id,
                col(ChatMessage.conversation_id) == conversation_id,
            )
        )
        session.delete(conversation)
    session.commit()
    return {"ok": True}


@router.post("", summary="聊天（SSE 流式 + Function Calling）")
async def chat(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> StreamingResponse:
    user_id = current_user.id or 0
    user_snapshot = current_user.model_copy(deep=True)
    # Resolve conversation before enforcing quota so a bad conversation_id doesn't consume budget.
    conversation: Conversation | None
    if payload.conversation_id is not None:
        conversation = conversation_service.owned_conversation(
            session, user_id, payload.conversation_id
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail="对话不存在")
    else:
        # Backward-compatible single-thread behavior: continue the user's latest conversation.
        conversation = conversation_service.latest_conversation(session, user_id)

    quota = await enforce_ai_quota(session.get_bind(), user_id)
    reservation_id = quota.get("reservation_id") if isinstance(quota, dict) else None
    if conversation is None:
        conversation = conversation_service.create_conversation(session, user_id)
    conversation_id = int(conversation.id or 0)
    message = payload.message

    if payload.history is not None:
        history = [{"role": m.role, "content": m.content} for m in payload.history][-10:]
    else:
        rows = session.exec(
            select(ChatMessage)
            .where(
                ChatMessage.user_id == user_id,
                ChatMessage.conversation_id == conversation_id,
            )
            .order_by(desc(col(ChatMessage.id)))
            .limit(10)
        ).all()
        history = [{"role": m.role, "content": m.content} for m in reversed(rows)]

    if getattr(user_snapshot, "memory_enabled", True):
        memory_items = user_memory.list_user_memory(session, user_id)[: user_memory.MAX_MEMORY_ITEMS]
        memory_block = user_memory.memory_prompt_block(memory_items)
    else:
        memory_block = ""

    bind = session.get_bind()
    # StreamingResponse 的生成器在依赖清理之后才运行，这里自己开新 session。
    session.close()

    async def event_stream():
        assistant_parts: list[str] = []
        tools_used: list[str] = []
        try:
            with Session(bind) as db:
                conv = db.get(Conversation, conversation_id)
                if conv is not None:
                    conversation_service.maybe_set_auto_title(db, conv, message)
                    conversation_service.touch_conversation(conv)
                    db.add(conv)
                db.add(ChatMessage(
                    user_id=user_id,
                    conversation_id=conversation_id,
                    role="user",
                    content=message,
                ))
                db.commit()

                async for event in run_agent(
                    message,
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
                            yield _sse({"type": "delta", "content": piece})
                    elif kind == "tool_call":
                        name = event.get("name") or ""
                        tools_used.append(name)
                        yield _sse({
                            "type": "tool_call",
                            "name": name,
                            "args": event.get("arguments") or {},
                            "summary": _tool_summary(name, event.get("result")),
                        })
                    elif kind == "done":
                        final_content = "".join(assistant_parts)
                        meal_plan = event.get("meal_plan")
                        if meal_plan and not final_content.strip():
                            final_content = "已为你生成餐单，详情见下方卡片。"
                        is_fallback = event.get("finish_reason") == "fallback"
                        engine = event.get("engine") or ("rule" if is_fallback else "llm")
                        if is_fallback and engine == "rule":
                            yield _sse({
                                "type": "error",
                                "message": "AI 服务暂时不可用，已使用本地推荐",
                            })
                        elif is_fallback and engine == "web":
                            yield _sse({
                                "type": "error",
                                "message": "模型暂时不可用，已自动联网搜索",
                            })
                        assistant_message_id = None
                        if final_content:
                            assistant_message = ChatMessage(
                                user_id=user_id,
                                conversation_id=conversation_id,
                                role="assistant",
                                content=final_content,
                                meal_plan=meal_plan,
                            )
                            db.add(assistant_message)
                            conv = db.get(Conversation, conversation_id)
                            if conv is not None:
                                conversation_service.touch_conversation(conv)
                                db.add(conv)
                            db.commit()
                            db.refresh(assistant_message)
                            assistant_message_id = assistant_message.id
                        conv = db.get(Conversation, conversation_id)
                        yield _sse({
                            "type": "final",
                            "content": final_content,
                            "tools_used": tools_used,
                            "engine": engine,
                            "message_id": assistant_message_id,
                            "conversation_id": conversation_id,
                            "conversation_title": conv.title if conv is not None else "新对话",
                            "meal_plan": meal_plan,
                        })
                        yield "data: [DONE]\n\n"
                        return

            yield _sse({"type": "error", "message": "聊天服务没有返回最终结果，请重试"})
            yield "data: [DONE]\n\n"
        except Exception:
            logger.exception("chat stream failed")
            if assistant_parts:
                try:
                    with Session(bind) as db:
                        db.add(ChatMessage(
                            user_id=user_id,
                            conversation_id=conversation_id,
                            role="assistant",
                            content="".join(assistant_parts),
                        ))
                        conv = db.get(Conversation, conversation_id)
                        if conv is not None:
                            conversation_service.touch_conversation(conv)
                            db.add(conv)
                        db.commit()
                except Exception:  # noqa: BLE001
                    pass
            yield _sse({"type": "error", "message": "聊天服务暂时不可用，请稍后再试"})
            yield "data: [DONE]\n\n"
        finally:
            await release_ai_reservation_async(bind, reservation_id)

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=SSE_HEADERS)
