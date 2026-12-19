"""Alembic environment: reuse the app's engine factory and SQLModel metadata.

Database URL precedence: ALEMBIC_DATABASE_URL env var > app settings.database_url.
Both SQLite (local) and PostgreSQL (postgresql+psycopg) are supported.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context

from app import models  # noqa: F401  (populate SQLModel.metadata)
from app.config import settings
from app.database import make_engine, normalize_database_url
from sqlmodel import SQLModel

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata


def database_url() -> str:
    return normalize_database_url(
        os.environ.get("ALEMBIC_DATABASE_URL") or settings.database_url
    )


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = make_engine(database_url())
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                render_as_batch=connection.dialect.name == "sqlite",
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
