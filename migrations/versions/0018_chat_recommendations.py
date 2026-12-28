"""chat message recommendation actions: persist "看做法" targets for history

Revision ID: 0018_chat_recommendations
Revises: 0017_chat_meal_plan_artifact
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0018_chat_recommendations"
down_revision: str | Sequence[str] | None = "0017_chat_meal_plan_artifact"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column(
            "chat_message", sa.Column("recommendations", sa.JSON(), nullable=True)
        )
        return
    columns = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("chat_message")
    }
    if "recommendations" not in columns:
        op.add_column(
            "chat_message", sa.Column("recommendations", sa.JSON(), nullable=True)
        )


def downgrade() -> None:
    if context.is_offline_mode():
        op.drop_column("chat_message", "recommendations")
        return
    columns = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("chat_message")
    }
    if "recommendations" in columns:
        with op.batch_alter_table("chat_message", schema=None) as batch_op:
            batch_op.drop_column("recommendations")
