"""conversations: per-conversation titles and chat_message grouping

Revision ID: 0011_conversations
Revises: 0010_memory_toggle
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import context, op

revision: str = "0011_conversations"
down_revision: str | Sequence[str] | None = "0010_memory_toggle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _make_title(text: str) -> str:
    value = " ".join((text or "").split()).strip().strip("。！？!?；;，,、 ")
    if not value:
        return "新对话"
    if len(value) > 18:
        value = value[:18].rstrip("。！？!?；;，,、 ") + "…"
    return value[:40]


def _create_conversation_table() -> None:
    op.create_table(
        "conversation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(length=40), nullable=False),
        sa.Column("title_is_auto", sa.Boolean(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("conversation", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_conversation_user_id"), ["user_id"], unique=False)


def _add_conversation_column() -> None:
    with op.batch_alter_table("chat_message", schema=None) as batch_op:
        batch_op.add_column(sa.Column("conversation_id", sa.Integer(), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_chat_message_conversation_id"), ["conversation_id"], unique=False
        )


def upgrade() -> None:
    if context.is_offline_mode():
        _create_conversation_table()
        _add_conversation_column()
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "conversation" not in inspector.get_table_names():
        _create_conversation_table()
        inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("chat_message")}
    if "conversation_id" not in columns:
        _add_conversation_column()

    # 旧版只有一个聊天流：把它归为一个“历史对话”，保留所有旧消息。
    rows = bind.execute(
        sa.text(
            "SELECT id, user_id, role, content FROM chat_message "
            "WHERE conversation_id IS NULL ORDER BY user_id, id"
        )
    ).mappings().all()
    groups: dict[int, list[dict[str, object]]] = {}
    for row in rows:
        groups.setdefault(int(row["user_id"]), []).append(dict(row))

    for user_id, messages in groups.items():
        first_user = next(
            (m for m in messages if m["role"] == "user" and str(m["content"]).strip()),
            None,
        )
        title = _make_title(str(first_user["content"]) if first_user else "历史对话")
        new_id = bind.execute(
            sa.text(
                "INSERT INTO conversation (user_id, title, title_is_auto, created_at, updated_at) "
                "VALUES (:user_id, :title, :auto, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) RETURNING id"
            ),
            {"user_id": user_id, "title": title, "auto": True},
        ).scalar_one()
        for message in messages:
            bind.execute(
                sa.text("UPDATE chat_message SET conversation_id = :cid WHERE id = :mid"),
                {"cid": new_id, "mid": message["id"]},
            )


def downgrade() -> None:
    with op.batch_alter_table("chat_message", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_chat_message_conversation_id"))
        batch_op.drop_column("conversation_id")
    with op.batch_alter_table("conversation", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_conversation_user_id"))
    op.drop_table("conversation")
