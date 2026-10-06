"""metric definitions: measure sources, build state, pre-aggregation mode, metadata

Each measure becomes the ClickHouse view ct_reporting.kv_<id>. See
docs/superpowers/plans/2026-10-02-metric-definitions.md, Task 1. The running service
applies the same statements idempotently at startup (app/main.py lifespan); this file is
the record.

Revision ID: 012_metric_definitions
Revises: 011_add_api_datasets
Create Date: 2026-10-03
"""
from alembic import op
import sqlalchemy as sa

revision = "012_metric_definitions"
down_revision = "011_add_api_datasets"
branch_labels = None
depends_on = None

_ACC_COLUMNS = [
    sa.Column("source_kind", sa.String(10), nullable=False, server_default="event"),
    sa.Column("source_view", sa.String(100), nullable=True),
    sa.Column("value_column", sa.String(100), nullable=True),
    sa.Column("time_column", sa.String(100), nullable=False, server_default="timestamp"),
    sa.Column("detail_level", sa.String(4), nullable=False, server_default="1h"),
    sa.Column("is_snapshot", sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column("build_status", sa.String(10), nullable=False, server_default="draft"),
    sa.Column("build_error", sa.Text(), nullable=True),
    sa.Column("built_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("built_mode", sa.String(10), nullable=True),
    sa.Column("refresh_minutes", sa.Integer(), nullable=True),
    sa.Column("owner", sa.String(100), nullable=True),
    sa.Column("definition", sa.Text(), nullable=True),
    sa.Column("standard_ref", sa.String(20), nullable=True),
    sa.Column("definition_version", sa.Integer(), nullable=False, server_default="1"),
    sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
]
_METRIC_COLUMNS = [
    sa.Column("compare_last_year", sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column("owner", sa.String(100), nullable=True),
    sa.Column("standard_ref", sa.String(20), nullable=True),
    sa.Column("definition_version", sa.Integer(), nullable=False, server_default="1"),
    sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
]
_CHECKS = {
    "accumulators_source_kind_check": "source_kind IN ('event','view')",
    "accumulators_detail_level_check": "detail_level IN ('1m','15m','1h','1d')",
    "accumulators_build_status_check": "build_status IN ('draft','live','error')",
    "accumulators_refresh_minutes_check": "refresh_minutes IS NULL OR refresh_minutes BETWEEN 1 AND 1440",
}


def upgrade() -> None:
    for col in _ACC_COLUMNS:
        op.add_column("accumulators", col)
    for col in _METRIC_COLUMNS:
        op.add_column("metrics", col)
    # preaggregate: NULL = automatic (on when a metric uses the measure)
    op.alter_column("accumulators", "preaggregate", nullable=True, server_default=None)
    op.execute("UPDATE accumulators SET preaggregate = NULL WHERE preaggregate = FALSE")
    for name, check in _CHECKS.items():
        op.create_check_constraint(name, "accumulators", check)


def downgrade() -> None:
    for name in _CHECKS:
        op.drop_constraint(name, "accumulators", type_="check")
    op.execute("UPDATE accumulators SET preaggregate = FALSE WHERE preaggregate IS NULL")
    op.alter_column("accumulators", "preaggregate", nullable=False, server_default=sa.false())
    for col in reversed(_METRIC_COLUMNS):
        op.drop_column("metrics", col.name)
    for col in reversed(_ACC_COLUMNS):
        op.drop_column("accumulators", col.name)
