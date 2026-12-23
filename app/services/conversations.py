"""对话（conversation）服务：自动标题、归属查询与旧消息回填。"""

from __future__ import annotations

from sqlalchemy import desc
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from app.models import ChatMessage, Conversation, utcnow

AUTO_TITLE_MAX_CHARS = 18
MAX_TITLE_CHARS = 40
DEFAULT_TITLE = "新对话"


def make_conversation_title(text: str) -> str:
    """从用户首条提问生成简短名称：压缩空白、去首尾句读，超长截断加省略号。"""
    value = " ".join((text or "").split()).strip()
    value = value.strip("。！？!?；;，,、 ")
    if not value:
        return DEFAULT_TITLE
    if len(value) > AUTO_TITLE_MAX_CHARS:
        value = value[:AUTO_TITLE_MAX_CHARS].rstrip("。！？!?；;，,、 ") + "…"
    return value[:MAX_TITLE_CHARS]


def list_conversations(session: Session, user_id: int) -> list[Conversation]:
    return list(
        session.exec(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(desc(col(Conversation.updated_at)), desc(col(Conversation.id)))
        ).all()
    )


def latest_conversation(session: Session, user_id: int) -> Conversation | None:
    return session.exec(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(desc(col(Conversation.updated_at)), desc(col(Conversation.id)))
        .limit(1)
    ).first()


def owned_conversation(session: Session, user_id: int, conversation_id: int) -> Conversation | None:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        return None
    return conversation


def create_conversation(session: Session, user_id: int, title: str | None = None) -> Conversation:
    chosen = (title or "").strip()[:MAX_TITLE_CHARS] or DEFAULT_TITLE
    conversation = Conversation(
        user_id=user_id,
        title=chosen,
        title_is_auto=chosen == DEFAULT_TITLE,
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)
    return conversation


def maybe_set_auto_title(session: Session, conversation: Conversation, message: str) -> bool:
    """只有用户的第一个问题（且名称仍为自动生成）才写入自动标题。"""
    if not conversation.title_is_auto:
        return False
    first_user_message = session.exec(
        select(ChatMessage.id)
        .where(
            ChatMessage.conversation_id == conversation.id,
            ChatMessage.role == "user",
        )
        .limit(1)
    ).first()
    if first_user_message is not None:
        return False
    conversation.title = make_conversation_title(message)
    return True


def touch_conversation(conversation: Conversation) -> None:
    conversation.updated_at = utcnow()


def backfill_legacy_conversations(engine: Engine) -> int:
    """把 conversation_id 为空的历史消息按用户归组，每组生成一条“历史对话”。"""
    with Session(engine) as session:
        legacy = list(
            session.exec(
                select(ChatMessage)
                .where(col(ChatMessage.conversation_id).is_(None))
                .order_by(col(ChatMessage.user_id), col(ChatMessage.id))
            ).all()
        )
        if not legacy:
            return 0

        groups: dict[int, list[ChatMessage]] = {}
        for message in legacy:
            groups.setdefault(message.user_id, []).append(message)

        for user_id, messages in groups.items():
            first_user = next(
                (m for m in messages if m.role == "user" and m.content.strip()),
                None,
            )
            first_time = messages[0].created_at or utcnow()
            last_time = messages[-1].created_at or first_time
            conversation = Conversation(
                user_id=user_id,
                title=make_conversation_title(first_user.content if first_user else "历史对话"),
                title_is_auto=True,
                created_at=first_time,
                updated_at=last_time,
            )
            session.add(conversation)
            session.flush()
            for message in messages:
                message.conversation_id = conversation.id
                session.add(message)
        session.commit()
        return len(groups)
