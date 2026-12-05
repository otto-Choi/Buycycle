"""account snapshots

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "account_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("saved_at_utc", sa.DateTime(), nullable=False),
        sa.Column("cash", sa.Integer(), nullable=False),
        sa.Column("orderable_cash", sa.Integer(), nullable=False),
        sa.Column("total_value", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "snapshot_holdings",
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("stock_code", sa.String(length=12), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("sellable_quantity", sa.Integer(), nullable=False),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("snapshot_id", "stock_code"),
    )


def downgrade() -> None:
    op.drop_table("snapshot_holdings")
    op.drop_table("account_snapshots")
