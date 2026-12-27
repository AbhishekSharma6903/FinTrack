"""
Jobs / job_runs read access for the gateway.

Mirrors the pattern already used by db_transactions.py — the gateway reads
these tables directly for the UI (Insights page "Recent activity"), without
going through the jobs-worker. The worker OWNS the write path; the gateway
OWNS the user-facing read path. One table, two different consumers, each
touching only what they need.

For the manual-trigger endpoint we DO NOT write to the DB from here — we
just forward the HTTP call to the jobs-worker's :8100 trigger API, so the
worker can hold a single lock-free view of "I'm running this job now."
"""

import os
import uuid
from datetime import datetime
from typing import Optional

import httpx
from sqlalchemy import (
    Column, String, DateTime, Boolean, ForeignKey, UniqueConstraint,
    Enum as SAEnum, select, desc,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


DATABASE_URL = os.getenv("DATABASE_URL", "").replace(
    "postgresql://", "postgresql+asyncpg://"
)
JOBS_WORKER_URL = os.getenv("JOBS_WORKER_URL", "http://jobs-worker:8100")

_engine = create_async_engine(DATABASE_URL, echo=False)
_SessionLocal = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


_JOB_RUN_STATUS = ("running", "success", "failed", "fallback")


class ScheduledJob(Base):
    __tablename__ = "scheduled_jobs"

    id         = Column(UUID(as_uuid=True), primary_key=True)
    user_id    = Column(String(100), nullable=False)
    name       = Column(String(100), nullable=False)
    cron       = Column(String(50),  nullable=False)
    enabled    = Column(Boolean, nullable=False)
    created_at = Column(DateTime)

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_jobs_user_name"),
    )


class JobRun(Base):
    __tablename__ = "job_runs"

    id          = Column(UUID(as_uuid=True), primary_key=True)
    job_id      = Column(UUID(as_uuid=True),
                         ForeignKey("scheduled_jobs.id", ondelete="CASCADE"),
                         nullable=False)
    user_id     = Column(String(100), nullable=False)
    started_at  = Column(DateTime,    nullable=False)
    finished_at = Column(DateTime,    nullable=True)
    status      = Column(SAEnum(*_JOB_RUN_STATUS, name="jobrunstatus",
                                native_enum=False, length=20), nullable=False)
    output      = Column(JSONB,       nullable=True)


# ── Reads ─────────────────────────────────────────────────────────────────

async def list_jobs(user_id: str) -> list[dict]:
    async with _SessionLocal() as session:
        result = await session.execute(
            select(ScheduledJob).where(ScheduledJob.user_id == user_id)
            .order_by(ScheduledJob.name)
        )
        rows = result.scalars().all()
    return [
        {
            "id":         str(r.id),
            "name":       r.name,
            "cron":       r.cron,
            "enabled":    r.enabled,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


async def list_runs(user_id: str, limit: int = 20) -> list[dict]:
    """Newest first — the UI slices the top 3 for the Insights activity feed."""
    async with _SessionLocal() as session:
        # Join to pull the job name alongside the run — saves a second query.
        result = await session.execute(
            select(JobRun, ScheduledJob.name)
            .join(ScheduledJob, JobRun.job_id == ScheduledJob.id)
            .where(JobRun.user_id == user_id)
            .order_by(desc(JobRun.started_at))
            .limit(limit)
        )
        rows = result.all()

    return [
        {
            "id":          str(run.id),
            "job_name":    name,
            "started_at":  run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "status":      run.status,
            # For the activity feed we only need a short preview; the UI can
            # re-fetch a specific row later if we ever add a detail view.
            "output":      run.output,
        }
        for (run, name) in rows
    ]


# ── Forward trigger to jobs-worker (no DB write from here) ────────────────

async def trigger_job(job_name: str, user_id: str) -> dict:
    """Fire-and-forget: the worker starts the job and immediately returns.
    The job_runs row is created by the worker itself — this keeps the
    'who writes what' story crystal clean (worker writes, gateway reads).
    """
    async with httpx.AsyncClient(timeout=5) as http:
        url = f"{JOBS_WORKER_URL}/trigger/{job_name}"
        r = await http.post(url, params={"user_id": user_id})
        r.raise_for_status()
        return r.json()
