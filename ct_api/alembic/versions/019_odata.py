"""ct-odata: per-client OData settings on api_clients

The running service makes these itself (the startup ALTERs in app/main.py); this
file is the record.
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


def downgrade() -> None:
    op.drop_column("api_clients", "tenant_db")
    op.drop_column("api_clients", "max_window_days")
    op.drop_column("api_clients", "odata_page_size")
