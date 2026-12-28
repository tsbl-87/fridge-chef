"""workout reminder scope: archive fitness and stop reminders

Revision ID: 0014_workout_reminder_scope
Revises: 0013_workout_habit
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import context, op

revision: str = "0014_workout_reminder_scope"
down_revision: str | Sequence[str] | None = "0013_workout_habit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        with op.batch_alter_table("workout_preference", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("archived_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True)
            )
        return
    columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("workout_preference")
    }
    if "archived_at" not in columns:
        with op.batch_alter_table("workout_preference", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("archived_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True)
            )


def downgrade() -> None:
    with op.batch_alter_table("workout_preference", schema=None) as batch_op:
        batch_op.drop_column("archived_at")
