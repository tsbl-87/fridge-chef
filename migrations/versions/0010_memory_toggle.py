"""memory_enabled toggle on user

Revision ID: 0010_memory_toggle
Revises: 0009_sensitive_consent
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0010_memory_toggle"
down_revision: str | Sequence[str] | None = "0009_sensitive_consent"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column(
            "user",
            sa.Column("memory_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        return
    bind = op.get_bind()
    columns = {col["name"] for col in sa.inspect(bind).get_columns("user")}
    if "memory_enabled" not in columns:
        with op.batch_alter_table("user") as batch:
            batch.add_column(
                sa.Column("memory_enabled", sa.Boolean(), nullable=False, server_default=sa.true())
            )


def downgrade() -> None:
    if context.is_offline_mode():
        with op.batch_alter_table("user") as batch:
            batch.drop_column("memory_enabled")
        return
    bind = op.get_bind()
    columns = {col["name"] for col in sa.inspect(bind).get_columns("user")}
    if "memory_enabled" in columns:
        with op.batch_alter_table("user") as batch:
            batch.drop_column("memory_enabled")
