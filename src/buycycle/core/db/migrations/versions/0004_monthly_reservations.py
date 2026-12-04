"""monthly reservations

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("reservations", sa.Column("monthly_key", sa.String(length=16), nullable=True))
    op.create_index("ix_reservations_monthly_key", "reservations", ["monthly_key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_reservations_monthly_key", table_name="reservations")
    op.drop_column("reservations", "monthly_key")
