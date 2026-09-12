"""Add cdc load mode to batch_feeds

Revision ID: 002
Revises: 001
Create Date: 2026-09-12

Recorded for reference. As with 001, the change is applied at runtime by the
idempotent statements in app/main.py's lifespan because Alembic has not been
initialised against the database.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "batch_feeds",
        sa.Column("keep_history", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column("batch_feeds", sa.Column("retention_months", sa.Integer(), nullable=True))
    op.alter_column("batch_feeds", "schedule_cron", existing_type=sa.String(100), nullable=True)

    op.drop_constraint("batch_feeds_load_mode_check", "batch_feeds", type_="check")
    op.create_check_constraint(
        "batch_feeds_load_mode_check",
        "batch_feeds",
        "load_mode IN ('full_refresh','incremental','snapshot_append','cdc')",
    )
    op.create_check_constraint(
        "batch_feeds_cdc_schedule_check",
        "batch_feeds",
        "load_mode = 'cdc' OR schedule_cron IS NOT NULL",
    )
    op.create_check_constraint(
        "batch_feeds_cdc_target_check",
        "batch_feeds",
        "load_mode <> 'cdc' OR (target_type = 'clickhouse' AND cardinality(primary_key_columns) > 0)",
    )


def downgrade() -> None:
    op.drop_constraint("batch_feeds_cdc_target_check", "batch_feeds", type_="check")
    op.drop_constraint("batch_feeds_cdc_schedule_check", "batch_feeds", type_="check")
    op.drop_constraint("batch_feeds_load_mode_check", "batch_feeds", type_="check")
    op.create_check_constraint(
        "batch_feeds_load_mode_check",
        "batch_feeds",
        "load_mode IN ('full_refresh','incremental','snapshot_append')",
    )
    op.alter_column("batch_feeds", "schedule_cron", existing_type=sa.String(100), nullable=False)
    op.drop_column("batch_feeds", "retention_months")
    op.drop_column("batch_feeds", "keep_history")
