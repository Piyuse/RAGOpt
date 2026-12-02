"""Add daily hosted usage counters."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hosted_usage",
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("action", sa.String(32), primary_key=True),
        sa.Column("scope", sa.String(36), primary_key=True),
        sa.Column("count", sa.Integer, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("hosted_usage")
