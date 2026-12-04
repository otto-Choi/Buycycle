"""orders table with buy and sell side

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.rename_table("buy_orders", "orders")
    with op.batch_alter_table("orders") as batch:
        batch.add_column(
            sa.Column("side", sa.String(length=4), nullable=False, server_default="buy")
        )
        batch.alter_column("requested_amount", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM orders WHERE side = 'sell'")
    with op.batch_alter_table("orders") as batch:
        batch.alter_column("requested_amount", existing_type=sa.Integer(), nullable=False)
        batch.drop_column("side")
    op.rename_table("orders", "buy_orders")
