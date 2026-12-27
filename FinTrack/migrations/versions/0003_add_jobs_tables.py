"""add scheduled_jobs and job_runs tables

Revision ID: 0003_add_jobs_tables
Revises: 0002_add_transaction_tags
Create Date: 2026-12-27

First *feature-driven* migration (0001 was baseline, 0002 was proof-of-flow).
Adds the two tables that back the new `jobs-worker` service:

  scheduled_jobs — one row per configured job (name, cron, user, enabled).
                   The worker reads this on boot and registers APScheduler
                   triggers from it, so job definitions aren't hardcoded in
                   Python only — they're real rows a future admin UI can edit.

  job_runs       — one row per execution (started_at, finished_at, status,
                   output). Gives us a history for debugging + the Insights
                   page "Recent activity" section. output is JSONB so each
                   job can store whatever structured data it wants.

No backfill needed — both tables start empty; the worker seeds the two
built-in jobs idempotently on startup.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0003_add_jobs_tables"
down_revision: Union[str, None] = "0002_add_transaction_tags"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Job-run status values. native_enum=False → plain VARCHAR + CHECK constraint,
# matching the pattern every other enum column uses in this schema.
_JOB_RUN_STATUS = ("running", "success", "failed", "fallback")


def upgrade() -> None:
    # ── scheduled_jobs ────────────────────────────────────────────────────
    op.create_table(
        "scheduled_jobs",
        sa.Column("id",          postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id",     sa.String(100), nullable=False),
        # `name` identifies the Python callable ("monthly_summary", "sip_reminder")
        # — the worker code looks up the function by this string.
        sa.Column("name",        sa.String(100), nullable=False),
        # Standard 5-field cron ("0 9 1 * *") — APScheduler parses this directly.
        sa.Column("cron",        sa.String(50),  nullable=False),
        sa.Column("enabled",     sa.Boolean,     nullable=False, server_default=sa.true()),
        sa.Column("created_at",  sa.DateTime,    nullable=True),
        # One row per (user, job name) — idempotent upserts rely on this.
        sa.UniqueConstraint("user_id", "name", name="uq_jobs_user_name"),
    )
    op.create_index("ix_scheduled_jobs_user_id", "scheduled_jobs", ["user_id"])

    # ── job_runs ──────────────────────────────────────────────────────────
    op.create_table(
        "job_runs",
        sa.Column("id",          postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("job_id",      postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("scheduled_jobs.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("user_id",     sa.String(100), nullable=False),
        sa.Column("started_at",  sa.DateTime,    nullable=False),
        sa.Column("finished_at", sa.DateTime,    nullable=True),
        sa.Column("status",      sa.Enum(*_JOB_RUN_STATUS, name="jobrunstatus",
                                         native_enum=False, length=20),
                  nullable=False),
        # Flexible output payload — monthly_summary writes the LLM/template text,
        # sip_reminder writes which days it checked, failures write the traceback.
        sa.Column("output",      postgresql.JSONB, nullable=True),
    )
    op.create_index("ix_job_runs_user_id",  "job_runs", ["user_id"])
    op.create_index("ix_job_runs_job_id",   "job_runs", ["job_id"])
    op.create_index("ix_job_runs_started",  "job_runs", ["started_at"])


def downgrade() -> None:
    # Child first (job_runs FKs scheduled_jobs).
    op.drop_index("ix_job_runs_started",  table_name="job_runs")
    op.drop_index("ix_job_runs_job_id",   table_name="job_runs")
    op.drop_index("ix_job_runs_user_id",  table_name="job_runs")
    op.drop_table("job_runs")

    op.drop_index("ix_scheduled_jobs_user_id", table_name="scheduled_jobs")
    op.drop_table("scheduled_jobs")
