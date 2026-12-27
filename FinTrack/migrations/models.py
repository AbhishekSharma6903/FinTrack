"""
Consolidated SQLAlchemy models for Alembic autogenerate.

All 7 tables that live in the FinTrack Postgres instance are declared here,
on one shared Base. Why duplicate instead of import?

  • Each MCP server (expense / budget / goals / invest) has its OWN Base
    class inside its OWN `models.py`. They're intentionally independent
    so services can be split later. Importing all of them here would
    require mixing 5 unrelated Base objects, which Alembic doesn't love.
  • ai-gateway's `conversations` table is defined in `memory.py` with yet
    another Base.
  • Keeping the authoritative shape here, in one place, lets autogenerate
    produce clean diffs AND makes schema review a one-file read.

If a service model changes, update the matching class here too — and
generate a new migration. Think of this file as the schema's "contract".
"""

from datetime import datetime
import uuid

from sqlalchemy import (
    Column, String, Numeric, DateTime, Text, Integer, Boolean, Index,
    ForeignKey, UniqueConstraint, Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Single shared Base so every table is discoverable via Base.metadata."""
    pass


# Enum value lists. The servers use native_enum=False + values_callable so the
# column is a plain VARCHAR with a CHECK constraint — we replicate that here.

_TXN_TYPE_VALUES    = ["expense", "income"]
_CATEGORY_VALUES    = [
    "food", "transport", "shopping", "entertainment", "health",
    "utilities", "emi", "investment", "salary", "freelance", "other",
]
_PAY_METHOD_VALUES  = ["upi", "cash", "credit_card", "debit_card", "net_banking", "other"]
_ASSET_TYPE_VALUES  = ["stock", "mutual_fund", "crypto", "gold", "fd"]
_GOAL_TYPE_VALUES   = ["savings", "habit"]
_GOAL_STATUS_VALUES = ["active", "completed", "paused", "cancelled"]


# ── expense-server → transactions ─────────────────────────────────────────

class Transaction(Base):
    __tablename__ = "transactions"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id        = Column(String(100), nullable=False, index=True)
    type           = Column(SAEnum(*_TXN_TYPE_VALUES, name="transactiontype",
                                   native_enum=False, length=20), nullable=False)
    amount         = Column(Numeric(12, 2), nullable=False)
    category       = Column(SAEnum(*_CATEGORY_VALUES, name="category",
                                   native_enum=False, length=20), nullable=False)
    description    = Column(Text, nullable=True)
    payment_method = Column(SAEnum(*_PAY_METHOD_VALUES, name="paymentmethod",
                                   native_enum=False, length=20), default="upi")
    merchant       = Column(String(200), nullable=True)
    notes          = Column(Text, nullable=True)
    created_at     = Column(DateTime, default=datetime.utcnow)
    transaction_at = Column(DateTime, default=datetime.utcnow)
    # Added in migration 0002_add_transaction_tags — nullable TEXT[] for
    # future tagging. No service reads/writes it yet.
    tags           = Column(ARRAY(Text), nullable=True)


# ── budget-server → budgets ───────────────────────────────────────────────

class Budget(Base):
    __tablename__ = "budgets"

    id                  = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id             = Column(String(100), nullable=False, index=True)
    category            = Column(SAEnum(*_CATEGORY_VALUES, name="category",
                                        native_enum=False, length=20), nullable=False)
    monthly_limit       = Column(Numeric(12, 2), nullable=False)
    alert_threshold_pct = Column(Integer, default=80, nullable=False)
    created_at          = Column(DateTime, default=datetime.utcnow)
    updated_at          = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "category", name="uq_user_category"),
    )


# ── invest-server → holdings + sip_entries ────────────────────────────────

class Holding(Base):
    __tablename__ = "holdings"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id        = Column(String(100), nullable=False, index=True)
    symbol         = Column(String(20),  nullable=False)
    name           = Column(String(200), nullable=False)
    asset_type     = Column(SAEnum(*_ASSET_TYPE_VALUES, name="assettype",
                                   native_enum=False, length=20), nullable=False)
    quantity       = Column(Numeric(18, 6), nullable=False)
    avg_buy_price  = Column(Numeric(12, 2), nullable=False)
    total_invested = Column(Numeric(14, 2), nullable=False)
    notes          = Column(Text, nullable=True)
    created_at     = Column(DateTime, default=datetime.utcnow)
    updated_at     = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SipEntry(Base):
    __tablename__ = "sip_entries"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id    = Column(String(100), nullable=False, index=True)
    symbol     = Column(String(20),  nullable=False)
    amount     = Column(Numeric(12, 2), nullable=False)
    sip_date   = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)


# ── goals-server → goals + goal_contributions ─────────────────────────────

class Goal(Base):
    __tablename__ = "goals"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id        = Column(String(100), nullable=False, index=True)
    title          = Column(String(200), nullable=False)
    goal_type      = Column(SAEnum(*_GOAL_TYPE_VALUES, name="goaltype",
                                   native_enum=False, length=20), nullable=False)
    status         = Column(SAEnum(*_GOAL_STATUS_VALUES, name="goalstatus",
                                   native_enum=False, length=20),
                            default="active", nullable=False)
    target_amount  = Column(Numeric(14, 2), nullable=True)
    current_amount = Column(Numeric(14, 2), default=0)
    deadline       = Column(DateTime, nullable=True)
    habit_category = Column(String(20), nullable=True)
    habit_limit    = Column(Numeric(12, 2), nullable=True)
    notes          = Column(Text, nullable=True)
    created_at     = Column(DateTime, default=datetime.utcnow)
    updated_at     = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class GoalContribution(Base):
    __tablename__ = "goal_contributions"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id    = Column(String(100), nullable=False, index=True)
    goal_id    = Column(UUID(as_uuid=True), ForeignKey("goals.id"), nullable=False)
    amount     = Column(Numeric(12, 2), nullable=False)
    note       = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


# ── ai-gateway → conversations (chat history) ─────────────────────────────

class ConversationMessage(Base):
    __tablename__ = "conversations"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id      = Column(String(100), nullable=False, index=True)
    role         = Column(String(20),  nullable=False)
    content      = Column(Text,        nullable=True)
    tool_calls   = Column(JSONB,       nullable=True)
    tool_call_id = Column(String(100), nullable=True)
    created_at   = Column(DateTime,    nullable=False, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_conv_user_created", "user_id", "created_at"),
    )


# ── jobs-worker → scheduled_jobs + job_runs (added in migration 0003) ─────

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
