"""AI token quota reservation and per-user lock (T-187)

Revision ID: 0004_ai_quota_reservation
Revises: 0003_adaptive_tdee
Create Date: 2026-12-20 15:00:00
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
import sqlmodel


revision: str = '0004_ai_quota_reservation'
down_revision: Union[str, Sequence[str], None] = '0003_adaptive_tdee'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not context.is_offline_mode():
        tables = set(sa.inspect(op.get_bind()).get_table_names())
        if "ai_quota_reservation" in tables and "ai_quota_lock" in tables:
            return
    op.create_table('ai_quota_lock',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('touched_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('ai_quota_reservation',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('tokens', sa.Integer(), nullable=False),
    sa.Column('created_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.Column('expires_at', sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['user.id']),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ai_quota_reservation', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ai_quota_reservation_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_ai_quota_reservation_expires_at'), ['expires_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_ai_quota_reservation_user_id'), ['user_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('ai_quota_reservation', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ai_quota_reservation_user_id'))
        batch_op.drop_index(batch_op.f('ix_ai_quota_reservation_expires_at'))
        batch_op.drop_index(batch_op.f('ix_ai_quota_reservation_created_at'))
    op.drop_table('ai_quota_reservation')
    op.drop_table('ai_quota_lock')
