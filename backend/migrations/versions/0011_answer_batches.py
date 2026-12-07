"""Store held-out answer comparisons across retrieval finalists."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "answer_batches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("experiment_id", sa.Uuid(), sa.ForeignKey("experiments.id"), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("trial_numbers", sa.JSON(), nullable=False),
        sa.Column("question_ids", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_answer_batches_experiment_id", "answer_batches", ["experiment_id"])
    op.create_table(
        "answer_batch_items",
        sa.Column("batch_id", sa.Uuid(), sa.ForeignKey("answer_batches.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("number", sa.Integer(), primary_key=True),
        sa.Column("trial_number", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.Text()),
    )


def downgrade() -> None:
    op.drop_table("answer_batch_items")
    op.drop_index("ix_answer_batches_experiment_id", table_name="answer_batches")
    op.drop_table("answer_batches")
