"""workout habit: preferences and daily check-ins

Revision ID: 0013_workout_habit
Revises: 0012_protein_preference
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import context, op

revision: str = "0013_workout_habit"
down_revision: str | Sequence[str] | None = "0012_protein_preference"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_workout_preference() -> None:
    op.create_table(
        "workout_preference",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("reminder_enabled", sa.Boolean(), nullable=False),
        sa.Column("reminder_time", sqlmodel.sql.sqltypes.AutoString(length=5), nullable=False),
        sa.Column("reminder_days", sa.JSON(), nullable=True),
        sa.Column("weekly_goal", sa.Integer(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("workout_preference", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_workout_preference_user_id"), ["user_id"], unique=True
        )


def _create_workout_checkin() -> None:
    op.create_table(
        "workout_checkin",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("checkin_date", sa.Date(), nullable=False),
        sa.Column("kind", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("workout_id", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column("workout_name", sqlmodel.sql.sqltypes.AutoString(length=80), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("energy_before", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("soreness_before", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("completed_items", sa.JSON(), nullable=True),
        sa.Column("note", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "checkin_date", name="uq_workout_checkin_user_date"),
    )
    with op.batch_alter_table("workout_checkin", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_workout_checkin_checkin_date"), ["checkin_date"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_workout_checkin_user_date"),
            ["user_id", "checkin_date"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_workout_checkin_user_id"), ["user_id"], unique=False
        )


def upgrade() -> None:
    if context.is_offline_mode():
        _create_workout_preference()
        _create_workout_checkin()
        return
    names = set(sa.inspect(op.get_bind()).get_table_names())
    if "workout_preference" not in names:
        _create_workout_preference()
    if "workout_checkin" not in names:
        _create_workout_checkin()


def downgrade() -> None:
    op.drop_table("workout_checkin")
    op.drop_table("workout_preference")
