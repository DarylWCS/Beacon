"""Add target_type, target_config, snapshot_date_column to batch_feeds.

Also expands the load_mode check constraint to allow 'snapshot_append'.

Revision ID: 005
Revises: 004
Create Date: 2026-05-05
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "batch_feeds",
        sa.Column(
            "target_type",
            sa.String(50),
            nullable=False,
            server_default=sa.text("'postgres'"),
        ),
    )
    op.add_column(
        "batch_feeds",
        sa.Column(
            "target_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "batch_feeds",
        sa.Column("snapshot_date_column", sa.String(100), nullable=True),
    )

    op.drop_constraint("batch_feeds_load_mode_check", "batch_feeds", type_="check")
    op.create_check_constraint(
        "batch_feeds_load_mode_check",
        "batch_feeds",
        "load_mode in ('full_refresh','incremental','snapshot_append')",
    )


def downgrade() -> None:
    op.drop_constraint("batch_feeds_load_mode_check", "batch_feeds", type_="check")
    op.create_check_constraint(
        "batch_feeds_load_mode_check",
        "batch_feeds",
        "load_mode in ('full_refresh','incremental')",
    )
    op.drop_column("batch_feeds", "snapshot_date_column")
    op.drop_column("batch_feeds", "target_config")
    op.drop_column("batch_feeds", "target_type")
