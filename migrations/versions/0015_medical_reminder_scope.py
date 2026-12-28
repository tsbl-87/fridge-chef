"""medical reminder scope: opt-in weekly risk reminder and archive state

Revision ID: 0015_medical_reminder_scope
Revises: 0014_workout_reminder_scope
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import context, op

revision: str = "0015_medical_reminder_scope"
down_revision: str | Sequence[str] | None = "0014_workout_reminder_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_medical_preference() -> None:
    op.create_table(
        "medical_preference",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("reminder_enabled", sa.Boolean(), nullable=False),
        sa.Column("reminder_time", sqlmodel.sql.sqltypes.AutoString(length=5), nullable=False),
        sa.Column("reminder_weekday", sa.Integer(), nullable=False),
        sa.Column("archived_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("last_acknowledged_on", sa.Date(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("medical_preference", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_medical_preference_user_id"), ["user_id"], unique=True
        )


def upgrade() -> None:
    if context.is_offline_mode():
        _create_medical_preference()
        return
    if "medical_preference" not in sa.inspect(op.get_bind()).get_table_names():
        _create_medical_preference()


def downgrade() -> None:
    with op.batch_alter_table("medical_preference", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_medical_preference_user_id"))
    op.drop_table("medical_preference")
