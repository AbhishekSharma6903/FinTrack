"""
Database access for the jobs-worker.

Mirrors the three tables this service touches:
  - scheduled_jobs   (reads at boot, seeds built-ins idempotently)
  - job_runs         (writes one row per execution for history/debug)
  - conversations    (writes job output as an assistant message so it
                      appears in the chat log — same table ai-gateway's
                      memory.py owns)

All queries are async + asyncpg, matching the rest of the stack.
We intentionally do NOT import from the migrations/ module — this worker
is a deployable unit, and cross-folder Python imports inside a Docker
build context would be fragile. The models live here, small and focused.
"""

import os
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Column, String, DateTime, Boolean, ForeignKey, UniqueConstraint,
    Enum as SAEnum, Text, select, and_, desc,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


DATABASE_URL = os.getenv("DATABASE_URL", "").replace(
    "postgresql://", "postgresql+asyncpg://"
)

engine = create_async_engine(DATABASE_URL, echo=False, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


_JOB_RUN_STATUS = ("running", "success", "failed", "fallback")


class ScheduledJob(Base):
    __tablename__ = "scheduled_jobs"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id    = Column(String(100), nullable=False, index=True)
    name       = Column(String(100), nullable=False)
    cron       = Column(String(50),  nullable=False)
    enabled    = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_jobs_user_name"),
    )


class JobRun(Base):
    __tablename__ = "job_runs"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id      = Column(UUID(as_uuid=True),
                         ForeignKey("scheduled_jobs.id", ondelete="CASCADE"),
                         nullable=False)
    user_id     = Column(String(100), nullable=False, index=True)
    started_at  = Column(DateTime, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    status      = Column(SAEnum(*_JOB_RUN_STATUS, name="jobrunstatus",
                                native_enum=False, length=20), nullable=False)
    output      = Column(JSONB, nullable=True)


class ConversationMessage(Base):
    """Shared table with ai-gateway/memory.py. We only ever INSERT into this
    from jobs-worker — we write an assistant message so the next time the
    user loads the chat page, the job's output is visible."""
    __tablename__ = "conversations"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id      = Column(String(100), nullable=False, index=True)
    role         = Column(String(20),  nullable=False)
    content      = Column(Text,        nullable=True)
    tool_calls   = Column(JSONB,       nullable=True)
    tool_call_id = Column(String(100), nullable=True)
    created_at   = Column(DateTime,    nullable=False, default=datetime.utcnow)


# ── Helpers ───────────────────────────────────────────────────────────────

async def upsert_job(user_id: str, name: str, cron: str) -> ScheduledJob:
    """Idempotent: create the job if missing, else return the existing row.
    Called from worker startup to seed built-in jobs so running the worker
    twice (or redeploying it) never creates duplicates."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(ScheduledJob).where(and_(
                ScheduledJob.user_id == user_id,
                ScheduledJob.name    == name,
            ))
        )
        existing = result.scalar_one_or_none()
        if existing:
            return existing

        job = ScheduledJob(user_id=user_id, name=name, cron=cron, enabled=True)
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job


async def record_run_start(job: ScheduledJob) -> JobRun:
    async with SessionLocal() as session:
        run = JobRun(
            job_id=job.id,
            user_id=job.user_id,
            started_at=datetime.utcnow(),
            status="running",
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run


async def record_run_finish(run_id, status: str, output: Optional[dict]) -> None:
    async with SessionLocal() as session:
        result = await session.execute(select(JobRun).where(JobRun.id == run_id))
        run = result.scalar_one()
        run.finished_at = datetime.utcnow()
        run.status      = status
        run.output      = output
        await session.commit()


async def append_assistant_message(user_id: str, content: str) -> None:
    """Writes an assistant message into conversations so the job's output
    appears on the next chat page load. Mirrors how ai-gateway writes
    messages after a /chat turn."""
    async with SessionLocal() as session:
        session.add(ConversationMessage(
            user_id=user_id,
            role="assistant",
            content=content,
        ))
        await session.commit()
