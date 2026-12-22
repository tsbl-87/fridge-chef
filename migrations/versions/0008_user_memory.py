"""user_memory: explicit, editable long-term memory

Revision ID: 0008_user_memory
Revises: 0007_hardening
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import context, op

revision: str = "0008_user_memory"
down_revision: str | Sequence[str] | None = "0007_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        if "user_memory" in sa.inspect(bind).get_table_names():
            return
    op.create_table(
        "user_memory",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("content", sa.String(length=240), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("source_message_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("user_memory", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_user_memory_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("user_memory", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_user_memory_user_id"))
    op.drop_table("user_memory")
