"""add transactions.tags TEXT[] column

Revision ID: 0002_add_transaction_tags
Revises: 0001_baseline
Create Date: 2026-12-27

Purpose: first "real" migration on top of the baseline. Adds a nullable
TEXT[] column to `transactions` so a future tagging feature (e.g.
"#work", "#reimbursable") can land without a second schema change.

Why this migration exists in this PR:
  • Proves the full Alembic flow end-to-end (upgrade, then downgrade,
    then upgrade again) using a change that costs nothing at runtime
    — a nullable column is a safe, non-breaking addition.
  • Nothing in the codebase reads the column yet; the models aren't
    updated, the API doesn't surface it, the UI doesn't render it.
    When we eventually wire the tagging feature we'll add those pieces
    and the DB will already be ready.

No data backfill needed — the column defaults to NULL.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0002_add_transaction_tags"
down_revision: Union[str, None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres-native TEXT[] — supports index lookups via GIN later if needed.
    op.add_column(
        "transactions",
        sa.Column("tags", postgresql.ARRAY(sa.Text), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("transactions", "tags")
