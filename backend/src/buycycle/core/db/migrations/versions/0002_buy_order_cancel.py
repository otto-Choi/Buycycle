"""buy order cancel fields

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("buy_orders") as batch:
        batch.add_column(sa.Column("org_no", sa.String(length=10), nullable=True))
        batch.add_column(
            sa.Column("canceled_quantity", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("buy_orders") as batch:
        batch.drop_column("canceled_quantity")
        batch.drop_column("org_no")
