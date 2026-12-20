"""SDD V1.0 full coverage: nutrition fields, food catalog, exercise logs

Revision ID: 0006_sdd_full_coverage
Revises: 0005_step_images
Create Date: 2026-12-20 21:00:00
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
import sqlmodel


revision: str = "0006_sdd_full_coverage"
down_revision: Union[str, Sequence[str], None] = "0005_step_images"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    if context.is_offline_mode():
        return set()
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _tables() -> set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    tables = _tables()
    user_cols = _columns("user") if "user" in tables else set()
    meal_cols = _columns("meal_log") if "meal_log" in tables else set()

    if "user" in tables:
        with op.batch_alter_table("user", schema=None) as batch_op:
            if "chronic_tags" not in user_cols:
                batch_op.add_column(sa.Column("chronic_tags", sa.JSON(), nullable=True))
            if "training_days_per_week" not in user_cols:
                batch_op.add_column(sa.Column("training_days_per_week", sa.Integer(), nullable=True))

    if "meal_log" in tables:
        with op.batch_alter_table("meal_log", schema=None) as batch_op:
            if "weight_g" not in meal_cols:
                batch_op.add_column(sa.Column("weight_g", sa.Float(), nullable=True))
            if "carbs_g" not in meal_cols:
                batch_op.add_column(sa.Column("carbs_g", sa.Float(), nullable=False, server_default=sa.text("0")))
            if "fat_g" not in meal_cols:
                batch_op.add_column(sa.Column("fat_g", sa.Float(), nullable=False, server_default=sa.text("0")))
            if "fiber_g" not in meal_cols:
                batch_op.add_column(sa.Column("fiber_g", sa.Float(), nullable=False, server_default=sa.text("0")))
            if "added_sugar_g" not in meal_cols:
                batch_op.add_column(sa.Column("added_sugar_g", sa.Float(), nullable=False, server_default=sa.text("0")))
            if "sodium_mg" not in meal_cols:
                batch_op.add_column(sa.Column("sodium_mg", sa.Float(), nullable=True))
            if "gi_value" not in meal_cols:
                batch_op.add_column(sa.Column("gi_value", sa.Integer(), nullable=True))
            if "purine_level" not in meal_cols:
                batch_op.add_column(sa.Column("purine_level", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
            if "image_url" not in meal_cols:
                batch_op.add_column(sa.Column("image_url", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
            if "food_groups" not in meal_cols:
                batch_op.add_column(sa.Column("food_groups", sa.JSON(), nullable=True))
            if "risk_flags" not in meal_cols:
                batch_op.add_column(sa.Column("risk_flags", sa.JSON(), nullable=True))

    if "food_nutrition" not in tables:
        op.create_table(
            "food_nutrition",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("food_name", sqlmodel.sql.sqltypes.AutoString(length=80), nullable=False),
            sa.Column("aliases", sa.JSON(), nullable=True),
            sa.Column("food_group", sqlmodel.sql.sqltypes.AutoString(length=30), nullable=False),
            sa.Column("calories_kcal", sa.Float(), nullable=False),
            sa.Column("protein_g", sa.Float(), nullable=False),
            sa.Column("carbs_g", sa.Float(), nullable=False),
            sa.Column("fat_g", sa.Float(), nullable=False),
            sa.Column("fiber_g", sa.Float(), nullable=False),
            sa.Column("sodium_mg", sa.Float(), nullable=False),
            sa.Column("added_sugar_g", sa.Float(), nullable=False),
            sa.Column("gi_value", sa.Integer(), nullable=True),
            sa.Column("purine_mg", sa.Float(), nullable=False),
            sa.Column("purine_level", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("serving_grams", sa.Float(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        with op.batch_alter_table("food_nutrition", schema=None) as batch_op:
            batch_op.create_index(batch_op.f("ix_food_nutrition_food_name"), ["food_name"], unique=True)

    if "exercise_log" not in tables:
        op.create_table(
            "exercise_log",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("exercise_name", sqlmodel.sql.sqltypes.AutoString(length=80), nullable=False),
            sa.Column("duration_minutes", sa.Float(), nullable=False),
            sa.Column("intensity", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("calories_burned", sa.Float(), nullable=False),
            sa.Column("note", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
            sa.Column("logged_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
            sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        with op.batch_alter_table("exercise_log", schema=None) as batch_op:
            batch_op.create_index(batch_op.f("ix_exercise_log_user_id"), ["user_id"], unique=False)
            batch_op.create_index(batch_op.f("ix_exercise_log_logged_at"), ["logged_at"], unique=False)


def downgrade() -> None:
    op.drop_table("exercise_log")
    op.drop_table("food_nutrition")
    with op.batch_alter_table("meal_log", schema=None) as batch_op:
        for name in (
            "risk_flags", "food_groups", "image_url", "purine_level", "gi_value",
            "sodium_mg", "added_sugar_g", "fiber_g", "fat_g", "carbs_g", "weight_g",
        ):
            batch_op.drop_column(name)
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.drop_column("training_days_per_week")
        batch_op.drop_column("chronic_tags")
