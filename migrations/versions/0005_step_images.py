"""optional step_images for recipe steps (T-189)

Revision ID: 0005_step_images
Revises: 0004_ai_quota_reservation
Create Date: 2026-12-20 15:20:00
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = '0005_step_images'
down_revision: Union[str, Sequence[str], None] = '0004_ai_quota_reservation'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not context.is_offline_mode():
        columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("recipe")}
        if "step_images" in columns:
            return
    op.add_column(
        'recipe',
        sa.Column(
            'step_images',
            sa.JSON(),
            nullable=True,
            server_default=sa.text("'[]'"),
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table('recipe', schema=None) as batch_op:
        batch_op.drop_column('step_images')
