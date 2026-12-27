"""medical action loop: daily small healthy actions and check-ins

Revision ID: 0016_medical_action_loop
Revises: 0015_medical_reminder_scope
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import context, op

revision: str = "0016_medical_action_loop"
down_revision: str | Sequence[str] | None = "0015_medical_reminder_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_medical_action_checkin() -> None:
    op.create_table(
        "medical_action_checkin",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("checkin_date", sa.Date(), nullable=False),
        sa.Column("action_ids", sa.JSON(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "checkin_date", name="uq_medical_action_checkin_user_date"),
    )
    with op.batch_alter_table("medical_action_checkin", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_medical_action_checkin_checkin_date"), ["checkin_date"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_medical_action_checkin_user_date"),
            ["user_id", "checkin_date"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_medical_action_checkin_user_id"), ["user_id"], unique=False
        )


def upgrade() -> None:
    if context.is_offline_mode():
        _create_medical_action_checkin()
        return
    if "medical_action_checkin" not in sa.inspect(op.get_bind()).get_table_names():
        _create_medical_action_checkin()


def downgrade() -> None:
    op.drop_table("medical_action_checkin")
