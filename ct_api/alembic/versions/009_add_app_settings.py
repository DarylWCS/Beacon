"""add app_settings key-value table

Revision ID: 009_add_app_settings
Revises: 008_add_connections
Create Date: 2026-07-15
"""
from alembic import op
import sqlalchemy as sa

revision = "009_add_app_settings"
down_revision = "008_add_connections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
