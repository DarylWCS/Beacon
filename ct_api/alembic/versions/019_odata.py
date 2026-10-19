"""ct-odata: per-client OData settings on api_clients, and odata_views

The running service makes these itself (the startup ALTERs in app/main.py for the
columns, create_all for the table); this file is the record.
Design: docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md.

Revision ID: 019_odata
Revises: 018_insight_cards
Create Date: 2026-10-19
"""
import sqlalchemy as sa
from alembic import op

revision = "019_odata"
down_revision = "018_insight_cards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("api_clients", sa.Column("odata_page_size", sa.Integer(), nullable=False,
                                           server_default="10000"))
    op.add_column("api_clients", sa.Column("max_window_days", sa.Integer(), nullable=False,
                                           server_default="92"))
    op.add_column("api_clients", sa.Column("tenant_db", sa.String(100), nullable=False,
                                           server_default="ct_reporting"))
    op.create_table(
        "odata_views",
        sa.Column("view", sa.String(200), primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("date_column", sa.String(200), nullable=True),
        sa.Column("key_columns", sa.JSON(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("odata_views")
    op.drop_column("api_clients", "tenant_db")
    op.drop_column("api_clients", "max_window_days")
    op.drop_column("api_clients", "odata_page_size")
