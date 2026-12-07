"""reservation runner last run

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runner_switch") as batch:
        batch.add_column(sa.Column("last_run_at_utc", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("last_run_text", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runner_switch") as batch:
        batch.drop_column("last_run_text")
        batch.drop_column("last_run_at_utc")
