"""tenant_readers: ClickHouse accounts that read ct_reporting directly, and their tenant

Copied by ct-api to ct_admin.tenant_users for the tenant row policies (tenancy phase 4).
The running service creates the table with create_all; this file is the record.

Revision ID: 015_tenant_readers
Revises: 014_company_thresholds
Create Date: 2026-10-11
"""
from alembic import op
import sqlalchemy as sa

revision = "015_tenant_readers"
down_revision = "014_company_thresholds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_readers",
        sa.Column("clickhouse_user", sa.String(100), primary_key=True),
        sa.Column("tenant_id", sa.SmallInteger(),
                  sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("tenant_readers")
