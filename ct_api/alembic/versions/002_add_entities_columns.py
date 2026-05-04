"""Add columns array to entity_trackers and create entities runtime table.

Revision ID: 002
Revises: 001
Create Date: 2026-05-04
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entity_trackers",
        sa.Column(
            "columns",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )

    op.create_table(
        "entities",
        sa.Column("tracker_id", sa.String(50), nullable=False),
        sa.Column("entity_key", sa.String(200), nullable=False),
        sa.Column(
            "data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tracker_id"], ["entity_trackers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("tracker_id", "entity_key"),
    )
    op.create_index("entities_updated_at_idx", "entities", ["updated_at"])


def downgrade() -> None:
    op.drop_index("entities_updated_at_idx", table_name="entities")
    op.drop_table("entities")
    op.drop_column("entity_trackers", "columns")
