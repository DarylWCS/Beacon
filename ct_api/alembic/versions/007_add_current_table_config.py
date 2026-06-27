"""Add current-state table config to event_types.

Revision ID: 007
Revises: 006_add_atlas_tables
Create Date: 2026-06-27

NOTE: Alembic is not run against the live Cloud SQL ct_config; this file is for
record/parity. The columns are applied to the live DB by idempotent direct
ALTER TABLE (see the Slice 2 plan, Task 7).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "007"
down_revision = "006_add_atlas_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "event_types",
        sa.Column("enable_current_table", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "event_types",
        sa.Column("current_entity_key", postgresql.JSONB(astext_type=sa.Text()),
                  nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column(
        "event_types",
        sa.Column("current_version_field", sa.String(100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("event_types", "current_version_field")
    op.drop_column("event_types", "current_entity_key")
    op.drop_column("event_types", "enable_current_table")
