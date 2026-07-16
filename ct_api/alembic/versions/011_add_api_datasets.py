"""add api_datasets table

Revision ID: 011_add_api_datasets
Revises: 010_add_api_clients
Create Date: 2026-07-16
"""
from alembic import op
import sqlalchemy as sa

revision = "011_add_api_datasets"
down_revision = "010_add_api_clients"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_datasets",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sql_template", sa.Text(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("api_datasets")
