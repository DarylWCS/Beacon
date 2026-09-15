"""add connections table and batch_feeds connection FKs

Revision ID: 008_add_connections
Revises: 007
Create Date: 2026-07-13
"""
from alembic import op
import sqlalchemy as sa

revision = "008_add_connections"
down_revision = "007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connections",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("conn_type", sa.String(50), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("secrets_encrypted", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("name", name="connections_name_key"),
        sa.CheckConstraint(
            "conn_type in ('db2','postgres','snowflake','clickhouse')",
            name="connections_conn_type_check",
        ),
    )
    op.add_column("batch_feeds", sa.Column("source_connection_id", sa.String(50), nullable=True))
    op.add_column("batch_feeds", sa.Column("target_connection_id", sa.String(50), nullable=True))
    op.create_foreign_key(
        "batch_feeds_source_connection_fk", "batch_feeds", "connections",
        ["source_connection_id"], ["id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "batch_feeds_target_connection_fk", "batch_feeds", "connections",
        ["target_connection_id"], ["id"], ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("batch_feeds_target_connection_fk", "batch_feeds", type_="foreignkey")
    op.drop_constraint("batch_feeds_source_connection_fk", "batch_feeds", type_="foreignkey")
    op.drop_column("batch_feeds", "target_connection_id")
    op.drop_column("batch_feeds", "source_connection_id")
    op.drop_table("connections")
