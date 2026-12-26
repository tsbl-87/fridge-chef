"""prefer_high_quality_protein preference on user

Revision ID: 0012_protein_preference
Revises: 0011_conversations
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0012_protein_preference"
down_revision: str | Sequence[str] | None = "0011_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column(
            "user",
            sa.Column(
                "prefer_high_quality_protein",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
        )
        return
    bind = op.get_bind()
    columns = {col["name"] for col in sa.inspect(bind).get_columns("user")}
    if "prefer_high_quality_protein" not in columns:
        with op.batch_alter_table("user") as batch:
            batch.add_column(
                sa.Column(
                    "prefer_high_quality_protein",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.true(),
                )
            )


def downgrade() -> None:
    if context.is_offline_mode():
        with op.batch_alter_table("user") as batch:
            batch.drop_column("prefer_high_quality_protein")
        return
    bind = op.get_bind()
    columns = {col["name"] for col in sa.inspect(bind).get_columns("user")}
    if "prefer_high_quality_protein" in columns:
        with op.batch_alter_table("user") as batch:
            batch.drop_column("prefer_high_quality_protein")
