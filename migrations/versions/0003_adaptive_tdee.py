"""add user.tdee_confidence for adaptive TDEE (T-146)

Revision ID: 0003_adaptive_tdee
Revises: 0002_audit_event
Create Date: 2026-12-19 17:35:00

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
import sqlmodel


revision: str = '0003_adaptive_tdee'
down_revision: Union[str, Sequence[str], None] = '0002_audit_event'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not context.is_offline_mode():
        columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("user")}
        if "tdee_confidence" in columns:
            return
    op.add_column(
        'user',
        sa.Column('tdee_confidence', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.drop_column('tdee_confidence')
