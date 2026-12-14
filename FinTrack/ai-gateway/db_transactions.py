"""
Direct Postgres access to the `transactions` table from the gateway.

Why a separate module (not reusing expense-server's MCP tools):
  - UI needs filtering, pagination, PATCH — richer than MCP tools expose
  - Direct DB = no extra HTTP hop, much faster
  - Pattern mirrors memory.py which owns the `conversations` table

We DO NOT create the table here — expense-server is the schema owner and
runs Base.metadata.create_all() on its own startup. We only READ/WRITE
to existing rows.
"""

import os
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Column, String, Numeric, DateTime, Text, select, func, and_
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


# ── DB plumbing (reuse same URL as memory.py) ─────────────────────────────────
DATABASE_URL = os.getenv("DATABASE_URL", "").replace(
    "postgresql://", "postgresql+asyncpg://"
)
_engine = create_async_engine(DATABASE_URL, echo=False)
_SessionLocal = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# ── Transaction model — mirrors expense-server's model exactly ────────────────
# We duplicate the shape here because sharing a Python package across services
# would add deployment complexity. For 11 columns, redundancy is fine.
# If this ever drifts from expense-server, we'd see test failures.
class Transaction(Base):
    __tablename__ = "transactions"

    id             = Column(UUID(as_uuid=True), primary_key=True)
    user_id        = Column(String(100), nullable=False, index=True)
    type           = Column(String(20),  nullable=False)   # "expense" | "income"
    amount         = Column(Numeric(12, 2), nullable=False)
    category       = Column(String(20),  nullable=False)
    description    = Column(Text,        nullable=True)
    payment_method = Column(String(20),  nullable=True)
    merchant       = Column(String(200), nullable=True)
    notes          = Column(Text,        nullable=True)
    created_at     = Column(DateTime,    nullable=False)
    transaction_at = Column(DateTime,    nullable=False)


# ── Dependency for FastAPI ────────────────────────────────────────────────────
async def get_db():
    """Yields a session per request; closes on exit."""
    async with _SessionLocal() as session:
        yield session


# ── Query helpers ─────────────────────────────────────────────────────────────

def _month_range(month: Optional[str]) -> tuple[Optional[datetime], Optional[datetime]]:
    """
    Parse a 'YYYY-MM' query param into [start_of_month, start_of_next_month).
    Returns (None, None) if month is None/invalid so the caller skips filtering.
    """
    if not month:
        return (None, None)
    try:
        year, m = month.split("-")
        start = datetime(int(year), int(m), 1)
        # First day of NEXT month = half-open upper bound
        end = datetime(int(year) + (1 if int(m) == 12 else 0),
                       1 if int(m) == 12 else int(m) + 1, 1)
        return (start, end)
    except (ValueError, IndexError):
        return (None, None)


async def list_transactions(
    user_id: str,
    month: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 500,
) -> list[dict]:
    """Return rows for the UI table — ordered newest-first."""
    start, end = _month_range(month)

    filters = [Transaction.user_id == user_id]
    if start and end:
        filters.append(Transaction.transaction_at >= start)
        filters.append(Transaction.transaction_at < end)
    if category:
        filters.append(Transaction.category == category)

    async with _SessionLocal() as session:
        result = await session.execute(
            select(Transaction)
            .where(and_(*filters))
            .order_by(Transaction.transaction_at.desc())
            .limit(limit)
        )
        rows = result.scalars().all()

    return [
        {
            "id":             str(r.id),
            "amount":         float(r.amount),
            "type":           r.type,
            "category":       r.category,
            "description":    r.description,
            "merchant":       r.merchant,
            "payment_method": r.payment_method,
            "transaction_at": r.transaction_at.isoformat(),
            "created_at":     r.created_at.isoformat(),
        }
        for r in rows
    ]


async def month_summary(user_id: str, month: Optional[str] = None) -> dict:
    """Return aggregates for the current (or specified) calendar month."""
    start, end = _month_range(month)
    if not start:   # default to current month
        now = datetime.utcnow()
        start = datetime(now.year, now.month, 1)
        end = datetime(now.year + (1 if now.month == 12 else 0),
                       1 if now.month == 12 else now.month + 1, 1)

    base_filters = [
        Transaction.user_id == user_id,
        Transaction.transaction_at >= start,
        Transaction.transaction_at < end,
    ]

    async with _SessionLocal() as session:
        # Total income
        income_row = await session.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0))
            .where(and_(*base_filters, Transaction.type == "income"))
        )
        total_income = float(income_row.scalar() or 0)

        # Total expense
        exp_row = await session.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0))
            .where(and_(*base_filters, Transaction.type == "expense"))
        )
        total_expense = float(exp_row.scalar() or 0)

        # By-category breakdown (expenses only)
        cat_rows = await session.execute(
            select(Transaction.category, func.sum(Transaction.amount))
            .where(and_(*base_filters, Transaction.type == "expense"))
            .group_by(Transaction.category)
        )
        by_category = {cat: float(amt) for cat, amt in cat_rows.all()}

    return {
        "month":         start.strftime("%Y-%m"),
        "income":        total_income,
        "expense":       total_expense,
        "saved":         round(total_income - total_expense, 2),
        "savings_rate":  round((total_income - total_expense) / total_income * 100, 1)
                         if total_income > 0 else 0,
        "by_category":   by_category,
        "transaction_count": sum(1 for _ in by_category),  # quick count
    }



# ── Mutation helpers ─────────────────────────────────────────────────────────

# Fields the UI is allowed to PATCH. Hard-coded whitelist so a rogue client
# can't try to overwrite `id` or `user_id`. This is defense-in-depth —
# even if someone sends {"user_id": "someone-else"}, it's ignored.
_PATCHABLE_FIELDS = {
    "amount", "category", "description", "merchant",
    "payment_method", "notes", "transaction_at",
}


async def update_transaction(
    transaction_id: str,
    user_id: str,
    updates: dict,
) -> Optional[dict]:
    """
    Update specific fields of a transaction.

    Returns the updated row as a dict, or None if the transaction doesn't
    exist / doesn't belong to this user.

    `updates` is a dict of {field_name: new_value}. Only keys in
    _PATCHABLE_FIELDS are applied; the rest are silently ignored
    (safer than raising — matches "forgiving input" REST best practice).
    """
    try:
        tx_uuid = uuid.UUID(transaction_id)
    except (ValueError, TypeError):
        return None   # malformed ID — treat as not-found

    # Normalize transaction_at if given as ISO string
    if "transaction_at" in updates and isinstance(updates["transaction_at"], str):
        try:
            updates["transaction_at"] = datetime.fromisoformat(
                updates["transaction_at"].replace("Z", "+00:00")
            )
        except ValueError:
            # Try date-only YYYY-MM-DD
            from datetime import time
            try:
                d = datetime.strptime(updates["transaction_at"], "%Y-%m-%d").date()
                updates["transaction_at"] = datetime.combine(d, time(12, 0, 0))
            except ValueError:
                del updates["transaction_at"]   # drop the invalid date

    # Filter to allowed fields only
    clean_updates = {k: v for k, v in updates.items() if k in _PATCHABLE_FIELDS}
    if not clean_updates:
        return None   # nothing to update

    async with _SessionLocal() as session:
        result = await session.execute(
            select(Transaction).where(
                and_(Transaction.id == tx_uuid, Transaction.user_id == user_id)
            )
        )
        tx = result.scalar_one_or_none()
        if tx is None:
            return None   # not found or not yours

        for k, v in clean_updates.items():
            setattr(tx, k, v)

        await session.commit()
        await session.refresh(tx)

        return {
            "id":             str(tx.id),
            "amount":         float(tx.amount),
            "type":           tx.type,
            "category":       tx.category,
            "description":    tx.description,
            "merchant":       tx.merchant,
            "payment_method": tx.payment_method,
            "transaction_at": tx.transaction_at.isoformat(),
            "updated_fields": list(clean_updates.keys()),
        }


async def delete_transaction_by_id(transaction_id: str, user_id: str) -> bool:
    """
    Delete a transaction. Returns True if a row was deleted, False otherwise
    (not found or not owned by this user).
    """
    try:
        tx_uuid = uuid.UUID(transaction_id)
    except (ValueError, TypeError):
        return False

    async with _SessionLocal() as session:
        result = await session.execute(
            select(Transaction).where(
                and_(Transaction.id == tx_uuid, Transaction.user_id == user_id)
            )
        )
        tx = result.scalar_one_or_none()
        if tx is None:
            return False

        await session.delete(tx)
        await session.commit()
        return True


# ── Reset-month (the "kill switch" for a bad month) ──────────────────────────

async def reset_month(user_id: str, month: str) -> dict:
    """
    Nuclear option: wipe a user's transactions for a specific month AND wipe
    their ENTIRE conversation history (since memory often references that
    month's spending — keeping chat but clearing data would create confused
    AI replies).

    Does NOT touch budgets, goals, holdings, SIPs — those span months and
    shouldn't die when one bad month is reset.

    Returns a dict reporting what was deleted so the UI can show "N txns
    + M messages cleared".
    """
    from sqlalchemy import delete, text

    start, end = _month_range(month)
    if not start or not end:
        return {"ok": False, "error": f"Invalid month format: {month!r} (expected YYYY-MM)"}

    async with _SessionLocal() as session:
        # Count transactions BEFORE deleting (so we can report it).
        tx_count_row = await session.execute(
            select(func.count(Transaction.id)).where(and_(
                Transaction.user_id == user_id,
                Transaction.transaction_at >= start,
                Transaction.transaction_at < end,
            ))
        )
        tx_count = int(tx_count_row.scalar() or 0)

        # Count conversations BEFORE deleting.
        # We use raw text here because the `conversations` table is owned by
        # memory.py in gateway — we don't want this module to import that one
        # (avoids circular-import risk). SQL is explicit and safe.
        conv_count_row = await session.execute(
            text("SELECT COUNT(*) FROM conversations WHERE user_id = :uid"),
            {"uid": user_id},
        )
        conv_count = int(conv_count_row.scalar() or 0)

        # Delete transactions for the month
        await session.execute(
            delete(Transaction).where(and_(
                Transaction.user_id == user_id,
                Transaction.transaction_at >= start,
                Transaction.transaction_at < end,
            ))
        )
        # Delete ALL conversations for the user (not just the month — see docstring)
        await session.execute(
            text("DELETE FROM conversations WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await session.commit()

    return {
        "ok":                 True,
        "month":              month,
        "transactions_deleted":  tx_count,
        "conversations_deleted": conv_count,
    }

