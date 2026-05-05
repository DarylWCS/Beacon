"""Add key_fields and key_separator to entity_trackers for composite keys.

Revision ID: 004
Revises: 003
Create Date: 2026-05-04
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entity_trackers",
        sa.Column(
            "key_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "entity_trackers",
        sa.Column(
            "key_separator",
            sa.String(10),
            nullable=False,
            server_default=sa.text("':'"),
        ),
    )
    # Backfill key_fields from key_field for existing rows
    op.execute(
        "UPDATE entity_trackers "
        "SET key_fields = jsonb_build_array(key_field) "
        "WHERE key_field IS NOT NULL AND key_field <> '' AND key_fields = '[]'::jsonb"
    )


def downgrade() -> None:
    op.drop_column("entity_trackers", "key_separator")
    op.drop_column("entity_trackers", "key_fields")
