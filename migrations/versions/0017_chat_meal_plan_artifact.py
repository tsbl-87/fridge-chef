"""chat message meal plan artifact: persist structured weekly meal-plan card

Revision ID: 0017_chat_meal_plan_artifact
Revises: 0016_medical_action_loop
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0017_chat_meal_plan_artifact"
down_revision: str | Sequence[str] | None = "0016_medical_action_loop"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column("chat_message", sa.Column("meal_plan", sa.JSON(), nullable=True))
        return
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("chat_message")}
    if "meal_plan" not in columns:
        op.add_column("chat_message", sa.Column("meal_plan", sa.JSON(), nullable=True))


def downgrade() -> None:
    if context.is_offline_mode():
        op.drop_column("chat_message", "meal_plan")
        return
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("chat_message")}
    if "meal_plan" in columns:
        with op.batch_alter_table("chat_message", schema=None) as batch_op:
            batch_op.drop_column("meal_plan")
