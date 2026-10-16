"""budget_activities and budgets: customer budgets and capacities, copied to ClickHouse

ct_config.budgets is the master copy of every budget; ct-api pushes each saved row to
ct_plan.budget_values and ct_reporting.dv_budget spreads it to days, so a budget is an
ordinary measure. The running service creates both tables with create_all, adds the
first-day-of-period CHECK in its startup ALTERs (app/main.py) and seeds the activities
(app/budgets/seed.py); this file is the record.

Revision ID: 016_budgets
Revises: 015_tenant_readers
Create Date: 2026-10-16
"""
from alembic import op
import sqlalchemy as sa

revision = "016_budgets"
down_revision = "015_tenant_readers"
branch_labels = None
depends_on = None

_ACTIVITIES = [
    ("picks", "Picks (shippers)", "shippers", "picks_shippers"),
    ("pick_units", "Picks (units)", "units", "pick_units"),
    ("received_pallets", "Received pallets", "pallets", None),
    ("received_cases", "Received cases", "cases", None),
    ("pick_capacity", "Picking capacity", "shippers", "picks_shippers"),
    ("receiving_capacity", "Receiving capacity", "pallets", None),
]


def upgrade() -> None:
    activities = op.create_table(
        "budget_activities",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("compare_measure_id", sa.String(100), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "budgets",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("tenant_id", sa.SmallInteger(), nullable=False),
        sa.Column("company_code", sa.String(20), nullable=False),
        sa.Column("facility_code", sa.String(10), nullable=False),
        sa.Column("warehouse_code", sa.String(10), nullable=False),
        sa.Column("section_code", sa.String(10), nullable=False, server_default=""),
        sa.Column("activity_code", sa.String(40),
                  sa.ForeignKey("budget_activities.code", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_type", sa.String(5), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("budget_value", sa.Numeric(18, 4), nullable=False),
        sa.Column("source", sa.String(10), nullable=False, server_default="manual"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.String(100), nullable=True),
        sa.Column("sync_version", sa.BigInteger(), nullable=False, server_default="1"),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "company_code", "facility_code", "warehouse_code",
                            "section_code", "activity_code", "period_type", "period_start",
                            name="budgets_natural_key"),
        sa.ForeignKeyConstraint(["tenant_id", "company_code"],
                                ["tenant_companies.tenant_id", "tenant_companies.company_code"],
                                ondelete="RESTRICT", name="budgets_company_fk"),
        sa.CheckConstraint("period_type IN ('day','week','month')", name="budgets_period_type_check"),
        sa.CheckConstraint("source IN ('manual','upload')", name="budgets_source_check"),
        sa.CheckConstraint(
            "(period_type <> 'month' OR EXTRACT(day FROM period_start) = 1) "
            "AND (period_type <> 'week' OR EXTRACT(isodow FROM period_start) = 1)",
            name="budgets_period_start_check"),
    )
    op.bulk_insert(activities, [
        {"code": c, "display_name": n, "unit": u, "compare_measure_id": m}
        for c, n, u, m in _ACTIVITIES])


def downgrade() -> None:
    op.drop_table("budgets")
    op.drop_table("budget_activities")
