"""
Alembic env.py — bootstraps a migration run.

Flow (Alembic convention, read top-to-bottom):
  1. Read DATABASE_URL from env (strip +asyncpg; Alembic is sync).
  2. Import target_metadata from the consolidated `models.py`.
  3. Run migrations either offline (dump SQL) or online (connect + apply).

Environment variable we expect:
  DATABASE_URL = postgresql://user:pass@host:port/db
                 (same string every FinTrack service uses)

If the value starts with postgresql+asyncpg:// we strip the driver suffix
so psycopg2 picks it up. Hardcoding psycopg2 means we avoid pulling the
asyncpg stack into the migrator container at all.
"""

import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from alembic import context

# Import our consolidated metadata (all 7 tables under one Base).
from models import Base


config = context.config

# Logging — pulls [loggers]/[handlers]/... from alembic.ini
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# ── Resolve the DB URL at runtime from the environment ────────────────────
# alembic.ini leaves sqlalchemy.url empty on purpose so this file is the
# single source of truth, and so secrets never live in a committed file.

_db_url = os.getenv("DATABASE_URL", "")
if not _db_url:
    raise RuntimeError(
        "DATABASE_URL is not set — the migrator container must be run with "
        "the same DATABASE_URL env var as the application services."
    )

# Alembic runs synchronous migrations; swap the asyncpg driver out for psycopg2.
_db_url = _db_url.replace("postgresql+asyncpg://", "postgresql://")

config.set_main_option("sqlalchemy.url", _db_url)

# This is what autogenerate compares against to produce diffs.
target_metadata = Base.metadata


# ──────────────────────────────────────────────────────────────────────────
# Offline mode: emits SQL without touching the DB. Handy for review / CI.
# Online mode: opens a connection and applies the migration. This is what
# the `migrator` compose service runs on `docker compose up`.
# ──────────────────────────────────────────────────────────────────────────

def run_migrations_offline() -> None:
    context.configure(
        url=_db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,            # catch column-type changes
        compare_server_default=True,  # catch default changes
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
