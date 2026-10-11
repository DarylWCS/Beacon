"""metrics.company_thresholds: per-company overrides of a metric's thresholds

[{tenant_id, company_code, red, amber, green}]; a company with a row uses it, every other
company the metric's `thresholds`. Published to ct_reporting.kv__thresholds with
tenant_id/company_code columns. The running service applies the same ALTER at startup
(app/main.py lifespan); this file is the record.

Revision ID: 014_company_thresholds
Revises: 013_tenants
Create Date: 2026-10-11
"""
from alembic import op
import sqlalchemy as sa

revision = "014_company_thresholds"
down_revision = "013_tenants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("metrics", sa.Column("company_thresholds", sa.JSON(), nullable=False,
                                       server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column("metrics", "company_thresholds")
