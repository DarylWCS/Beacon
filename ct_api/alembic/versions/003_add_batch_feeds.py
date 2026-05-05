"""Add batch_feeds, batch_feed_columns, batch_feed_runs.

Revision ID: 003
Revises: 002
Create Date: 2026-05-04
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "batch_feeds",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column(
            "source_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("target_schema", sa.String(100), nullable=False),
        sa.Column("target_table", sa.String(100), nullable=False),
        sa.Column("load_mode", sa.String(20), nullable=False),
        sa.Column("watermark_column", sa.String(100), nullable=True),
        sa.Column("watermark_value", sa.Text(), nullable=True),
        sa.Column(
            "primary_key_columns",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("schedule_cron", sa.String(100), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("batch_size", sa.Integer(), nullable=False, server_default=sa.text("5000")),
        sa.Column(
            "auto_create_target",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("name", name="batch_feeds_name_key"),
        sa.CheckConstraint(
            "load_mode in ('full_refresh','incremental')",
            name="batch_feeds_load_mode_check",
        ),
        sa.CheckConstraint(
            "load_mode <> 'incremental' or watermark_column is not null",
            name="batch_feeds_incremental_watermark_check",
        ),
    )

    op.create_table(
        "batch_feed_columns",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("feed_id", sa.String(50), nullable=False),
        sa.Column("source_column", sa.String(200), nullable=False),
        sa.Column("source_type", sa.String(50), nullable=True),
        sa.Column("target_column", sa.String(200), nullable=False),
        sa.Column("target_type", sa.String(100), nullable=False),
        sa.Column("transform", sa.Text(), nullable=True),
        sa.Column("nullable", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "is_primary_key",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["feed_id"], ["batch_feeds.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("feed_id", "target_column", name="batch_feed_columns_feed_target_key"),
        sa.UniqueConstraint("feed_id", "ordinal", name="batch_feed_columns_feed_ordinal_key"),
    )

    op.create_table(
        "batch_feed_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("feed_id", sa.String(50), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("rows_read", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("rows_written", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("watermark_before", sa.Text(), nullable=True),
        sa.Column("watermark_after", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("triggered_by", sa.String(20), nullable=False),
        sa.ForeignKeyConstraint(["feed_id"], ["batch_feeds.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "status in ('running','success','failed','cancelled')",
            name="batch_feed_runs_status_check",
        ),
        sa.CheckConstraint(
            "triggered_by in ('schedule','manual','api')",
            name="batch_feed_runs_triggered_by_check",
        ),
    )
    op.create_index(
        "batch_feed_runs_feed_started_idx",
        "batch_feed_runs",
        ["feed_id", sa.text("started_at desc")],
    )


def downgrade() -> None:
    op.drop_index("batch_feed_runs_feed_started_idx", table_name="batch_feed_runs")
    op.drop_table("batch_feed_runs")
    op.drop_table("batch_feed_columns")
    op.drop_table("batch_feeds")
