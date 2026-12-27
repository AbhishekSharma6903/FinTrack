"""baseline: initial 7-table schema

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-27

This is the "baseline" migration — it describes the schema that already
existed BEFORE Alembic was introduced (what create_all() used to build).

For existing deployments we `alembic stamp 0001_baseline` so this revision
is marked as already applied, without actually running the CREATEs. For
fresh databases (someone cloning the repo today), running this migration
is what builds the schema from scratch.

All tables live on the same shared metadata in `migrations/models.py`.
Enum columns use native_enum=False (plain VARCHAR with a CHECK constraint),
matching how the services declare them.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0001_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Enum value lists — mirrored from migrations/models.py. Duplicated inline
# so future readers can understand this migration without jumping files.
_TXN_TYPE    = ("expense", "income")
_CATEGORY    = ("food", "transport", "shopping", "entertainment", "health",
                "utilities", "emi", "investment", "salary", "freelance", "other")
_PAY_METHOD  = ("upi", "cash", "credit_card", "debit_card", "net_banking", "other")
_ASSET_TYPE  = ("stock", "mutual_fund", "crypto", "gold", "fd")
_GOAL_TYPE   = ("savings", "habit")
_GOAL_STATUS = ("active", "completed", "paused", "cancelled")


def upgrade() -> None:
    # ── transactions ──────────────────────────────────────────────────────
    op.create_table(
        "transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(100), nullable=False),
        sa.Column("type", sa.Enum(*_TXN_TYPE, name="transactiontype",
                                  native_enum=False, length=20), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("category", sa.Enum(*_CATEGORY, name="category",
                                      native_enum=False, length=20), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("payment_method", sa.Enum(*_PAY_METHOD, name="paymentmethod",
                                            native_enum=False, length=20)),
        sa.Column("merchant", sa.String(200), nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=True),
        sa.Column("transaction_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_transactions_user_id", "transactions", ["user_id"])

    # ── budgets ───────────────────────────────────────────────────────────
    op.create_table(
        "budgets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(100), nullable=False),
        sa.Column("category", sa.Enum(*_CATEGORY, name="category",
                                      native_enum=False, length=20), nullable=False),
        sa.Column("monthly_limit", sa.Numeric(12, 2), nullable=False),
        sa.Column("alert_threshold_pct", sa.Integer, nullable=False,
                  server_default="80"),
        sa.Column("created_at", sa.DateTime, nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("user_id", "category", name="uq_user_category"),
    )
    op.create_index("ix_budgets_user_id", "budgets", ["user_id"])

    # ── holdings ──────────────────────────────────────────────────────────
    op.create_table(
        "holdings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(100), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("asset_type", sa.Enum(*_ASSET_TYPE, name="assettype",
                                        native_enum=False, length=20), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("avg_buy_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_invested", sa.Numeric(14, 2), nullable=False),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_holdings_user_id", "holdings", ["user_id"])

    # ── sip_entries ───────────────────────────────────────────────────────
    op.create_table(
        "sip_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(100), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("sip_date", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_sip_entries_user_id", "sip_entries", ["user_id"])

    # ── goals ─────────────────────────────────────────────────────────────
    op.create_table(
        "goals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(100), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("goal_type", sa.Enum(*_GOAL_TYPE, name="goaltype",
                                       native_enum=False, length=20), nullable=False),
        sa.Column("status", sa.Enum(*_GOAL_STATUS, name="goalstatus",
                                    native_enum=False, length=20),
                  nullable=False, server_default="active"),
        sa.Column("target_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("current_amount", sa.Numeric(14, 2), nullable=True,
                  server_default="0"),
        sa.Column("deadline", sa.DateTime, nullable=True),
        sa.Column("habit_category", sa.String(20), nullable=True),
        sa.Column("habit_limit", sa.Numeric(12, 2), nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_goals_user_id", "goals", ["user_id"])

    # ── goal_contributions ────────────────────────────────────────────────
    op.create_table(
        "goal_contributions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(100), nullable=False),
        sa.Column("goal_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("goals.id"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_goal_contributions_user_id", "goal_contributions", ["user_id"])

    # ── conversations (ai-gateway owns this one) ─────────────────────────
    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(100), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text, nullable=True),
        sa.Column("tool_calls", postgresql.JSONB, nullable=True),
        sa.Column("tool_call_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_conversations_user_id", "conversations", ["user_id"])
    op.create_index("idx_conv_user_created", "conversations",
                    ["user_id", "created_at"])


def downgrade() -> None:
    # Order matters: drop child tables before parents. goal_contributions
    # has a FK to goals, so goals must drop last of that pair.
    op.drop_index("idx_conv_user_created", table_name="conversations")
    op.drop_index("ix_conversations_user_id", table_name="conversations")
    op.drop_table("conversations")

    op.drop_index("ix_goal_contributions_user_id", table_name="goal_contributions")
    op.drop_table("goal_contributions")

    op.drop_index("ix_goals_user_id", table_name="goals")
    op.drop_table("goals")

    op.drop_index("ix_sip_entries_user_id", table_name="sip_entries")
    op.drop_table("sip_entries")

    op.drop_index("ix_holdings_user_id", table_name="holdings")
    op.drop_table("holdings")

    op.drop_index("ix_budgets_user_id", table_name="budgets")
    op.drop_table("budgets")

    op.drop_index("ix_transactions_user_id", table_name="transactions")
    op.drop_table("transactions")
