"""tenant registry: tenants, tenant_companies, user_tenants

One time zone per tenant (replaces the tenant_timezone app setting); a company is a
cpy_cd inside one tenant; each user is in one tenant. See
docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md.
The running service creates the tables with create_all and seeds the deployment's
tenant at startup (app/main.py lifespan, app/tenancy.py); this file is the record.

Revision ID: 013_tenants
Revises: 012_metric_definitions
Create Date: 2026-10-11
"""
from alembic import op
import sqlalchemy as sa

revision = "013_tenants"
down_revision = "012_metric_definitions"
branch_labels = None
depends_on = None


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.SmallInteger(), primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_stamps(),
    )
    op.create_table(
        "tenant_companies",
        sa.Column("tenant_id", sa.SmallInteger(),
                  sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("company_code", sa.String(20), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_stamps(),
    )
    op.create_table(
        "user_tenants",
        sa.Column("user", sa.String(100), primary_key=True),
        sa.Column("tenant_id", sa.SmallInteger(),
                  sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        *_stamps(),
    )


def downgrade() -> None:
    op.drop_table("user_tenants")
    op.drop_table("tenant_companies")
    op.drop_table("tenants")
