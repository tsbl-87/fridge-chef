"""hardening: meal purine mg + composite indexes for date-range queries.

Revision ID: 0007_hardening
Revises: 0006_sdd_full_coverage
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0007_hardening"
down_revision: str | Sequence[str] | None = "0006_sdd_full_coverage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column("meal_log", sa.Column("purine_mg", sa.Float(), nullable=True))
        op.add_column("food_nutrition", sa.Column("source", sa.String(length=200), nullable=False, server_default="本地估算（课程演示近似值，非权威成分表）"))
        op.create_index("ix_meal_log_user_eaten_at", "meal_log", ["user_id", "eaten_at"], unique=False)
        op.create_index("ix_exercise_log_user_logged_at", "exercise_log", ["user_id", "logged_at"], unique=False)
        return
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    meal_cols = {col["name"] for col in inspector.get_columns("meal_log")}
    if "purine_mg" not in meal_cols:
        with op.batch_alter_table("meal_log") as batch:
            batch.add_column(sa.Column("purine_mg", sa.Float(), nullable=True))
    food_cols = {col["name"] for col in inspector.get_columns("food_nutrition")}
    if "source" not in food_cols:
        with op.batch_alter_table("food_nutrition") as batch:
            batch.add_column(sa.Column("source", sa.String(length=200), nullable=False, server_default="本地估算（课程演示近似值，非权威成分表）"))
    meal_indexes = {ix["name"] for ix in sa.inspect(bind).get_indexes("meal_log")}
    if "ix_meal_log_user_eaten_at" not in meal_indexes:
        op.create_index("ix_meal_log_user_eaten_at", "meal_log", ["user_id", "eaten_at"], unique=False)
    exercise_indexes = {ix["name"] for ix in sa.inspect(bind).get_indexes("exercise_log")}
    if "ix_exercise_log_user_logged_at" not in exercise_indexes:
        op.create_index("ix_exercise_log_user_logged_at", "exercise_log", ["user_id", "logged_at"], unique=False)


def downgrade() -> None:
    if context.is_offline_mode():
        op.drop_index("ix_exercise_log_user_logged_at", table_name="exercise_log")
        op.drop_index("ix_meal_log_user_eaten_at", table_name="meal_log")
        with op.batch_alter_table("food_nutrition") as batch:
            batch.drop_column("source")
        with op.batch_alter_table("meal_log") as batch:
            batch.drop_column("purine_mg")
        return
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    meal_indexes = {ix["name"] for ix in inspector.get_indexes("meal_log")}
    if "ix_meal_log_user_eaten_at" in meal_indexes:
        op.drop_index("ix_meal_log_user_eaten_at", table_name="meal_log")
    exercise_indexes = {ix["name"] for ix in inspector.get_indexes("exercise_log")}
    if "ix_exercise_log_user_logged_at" in exercise_indexes:
        op.drop_index("ix_exercise_log_user_logged_at", table_name="exercise_log")
    meal_cols = {col["name"] for col in sa.inspect(bind).get_columns("meal_log")}
    if "purine_mg" in meal_cols:
        with op.batch_alter_table("meal_log") as batch:
            batch.drop_column("purine_mg")
    food_cols = {col["name"] for col in sa.inspect(bind).get_columns("food_nutrition")}
    if "source" in food_cols:
        with op.batch_alter_table("food_nutrition") as batch:
            batch.drop_column("source")
