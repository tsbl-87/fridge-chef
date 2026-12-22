"""sensitive consent columns on user

Revision ID: 0009_sensitive_consent
Revises: 0008_user_memory
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import context, op

revision: str = "0009_sensitive_consent"
down_revision: str | Sequence[str] | None = "0008_user_memory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.add_column("user", sa.Column("sensitive_consent_version", sa.String(), nullable=True))
        op.add_column("user", sa.Column("sensitive_consent_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True))
        return
    bind = op.get_bind()
    columns = {col["name"] for col in sa.inspect(bind).get_columns("user")}
    if "sensitive_consent_version" not in columns:
        with op.batch_alter_table("user") as batch:
            batch.add_column(sa.Column("sensitive_consent_version", sa.String(), nullable=True))
    if "sensitive_consent_at" not in columns:
        with op.batch_alter_table("user") as batch:
            batch.add_column(sa.Column("sensitive_consent_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True))


def downgrade() -> None:
    if context.is_offline_mode():
        with op.batch_alter_table("user") as batch:
            batch.drop_column("sensitive_consent_at")
            batch.drop_column("sensitive_consent_version")
        return
    bind = op.get_bind()
    columns = {col["name"] for col in sa.inspect(bind).get_columns("user")}
    if "sensitive_consent_at" in columns:
        with op.batch_alter_table("user") as batch:
            batch.drop_column("sensitive_consent_at")
    if "sensitive_consent_version" in columns:
        with op.batch_alter_table("user") as batch:
            batch.drop_column("sensitive_consent_version")
