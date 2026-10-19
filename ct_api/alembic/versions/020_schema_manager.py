"""ClickHouse schema manager: registry, targets, state, changes, runs, releases, domains

The running service makes these itself (create_all at startup); this file is the record.
Design: docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md,
plan: docs/superpowers/plans/2026-10-19-clickhouse-schema-manager.md.

Revision ID: 020_schema_manager
Revises: 019_odata
Create Date: 2026-10-19
"""
import sqlalchemy as sa
from alembic import op

revision = "020_schema_manager"
down_revision = "019_odata"
branch_labels = None
depends_on = None


def _stamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True)]


def upgrade() -> None:
    op.create_table(
        "schema_objects",
        sa.Column("id", sa.String(300), primary_key=True),
        sa.Column("database", sa.String(100), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("layer", sa.String(20), nullable=False),
        sa.Column("origin", sa.String(20), nullable=False),
        sa.Column("origin_ref", sa.String(200)),
        sa.Column("ddl_file", sa.String(400)),
        sa.Column("generator", sa.String(200)),
        sa.Column("owner", sa.String(100)),
        sa.Column("description", sa.Text()),
        sa.Column("min_ch_version", sa.String(20)),
        sa.Column("depends_on", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        *_stamps(),
    )
    op.create_table(
        "schema_targets",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("connection_id", sa.String(50),
                  sa.ForeignKey("connections.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("environment", sa.String(20), nullable=False),
        sa.Column("is_reference", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ch_version", sa.String(40)),
        sa.Column("schema_version", sa.String(40)),
        sa.Column("ledger", sa.JSON()),
        sa.Column("last_check_at", sa.DateTime(timezone=True)),
        sa.Column("last_check", sa.JSON()),
        sa.Column("drift_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("bootstrap_status", sa.JSON()),
        *_stamps(),
    )
    op.create_table(
        "schema_object_state",
        sa.Column("target_id", sa.String(50),
                  sa.ForeignKey("schema_targets.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("object_id", sa.String(300), primary_key=True),
        sa.Column("exists", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("live_ddl_hash", sa.String(32)),
        sa.Column("expected_ddl_hash", sa.String(32)),
        sa.Column("live_ddl", sa.Text()),
        sa.Column("file_match", sa.Boolean()),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "schema_changes",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("migration_version", sa.String(20), unique=True),
        sa.Column("migration_file", sa.String(400)),
        sa.Column("created_by", sa.String(100)),
        sa.Column("approved_by", sa.String(100)),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("objects", sa.JSON(), nullable=False, server_default="[]"),
        *_stamps(),
    )
    op.create_table(
        "schema_apply_runs",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("change_id", sa.String(50)),
        sa.Column("target_id", sa.String(50),
                  sa.ForeignKey("schema_targets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(4)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("ok", sa.Boolean()),
        sa.Column("output", sa.Text()),
        sa.Column("error", sa.Text()),
    )
    op.create_table(
        "schema_releases",
        sa.Column("tag", sa.String(40), primary_key=True),
        sa.Column("migration_version", sa.String(20), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("snapshot_file", sa.String(400)),
    )
    op.create_table(
        "catalog_domains",
        sa.Column("name", sa.String(60), primary_key=True),
        sa.Column("description", sa.Text()),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.String(100)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "catalog_domain_patterns",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("pattern", sa.String(200), nullable=False),
        sa.Column("domain", sa.String(60)),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    for table in ("catalog_domain_patterns", "catalog_domains", "schema_releases",
                  "schema_apply_runs", "schema_changes", "schema_object_state",
                  "schema_targets", "schema_objects"):
        op.drop_table(table)
