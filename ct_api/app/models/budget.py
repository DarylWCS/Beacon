"""Budgets: numbers the customer decides (budgeted picks, received pallets, capacities),
keyed in or uploaded in ct-config and copied to ClickHouse ct_plan.budget_values, where
ct_reporting.dv_budget spreads them to days so a budget is an ordinary measure.

This table is the master copy (spec D2); ClickHouse never holds a budget it does not.
A delete is soft (deleted_at) until the copy has been told, so a failed push can always
be resynced (plan B6). sync_version orders the copies (B8); synced_at is NULL while a
write has not reached ClickHouse (B9).

Design: docs/superpowers/specs/2026-10-16-budgets-in-clickhouse-design.md
Plan:   docs/superpowers/plans/2026-10-16-budgets-in-clickhouse.md
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Numeric,
    SmallInteger, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, gen_uuid

PERIOD_TYPES = ("day", "week", "month")
SOURCES = ("manual", "upload")
# The natural key: one budget per scope, activity and period. ClickHouse orders by it.
KEY_COLUMNS = ("tenant_id", "company_code", "facility_code", "warehouse_code", "section_code",
               "activity_code", "period_type", "period_start")


class BudgetActivity(Base, TimestampMixin):
    """What can be budgeted (spec D5). The UI offers these; a budget needs one."""
    __tablename__ = "budget_activities"

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    # The actual it is normally compared with. Display only, so no FK to accumulators.
    compare_measure_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class Budget(Base, TimestampMixin):
    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint(*KEY_COLUMNS, name="budgets_natural_key"),
        ForeignKeyConstraint(["tenant_id", "company_code"],
                             ["tenant_companies.tenant_id", "tenant_companies.company_code"],
                             ondelete="RESTRICT", name="budgets_company_fk"),
        CheckConstraint("period_type IN ('day','week','month')", name="budgets_period_type_check"),
        CheckConstraint("source IN ('manual','upload')", name="budgets_source_check"),
        # First-day-of-period is checked in the schema, and on Postgres by a CHECK the
        # startup ALTERs add (app/main.py); EXTRACT(isodow) is not portable to SQLite.
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    tenant_id: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    company_code: Mapped[str] = mapped_column(String(20), nullable=False)
    facility_code: Mapped[str] = mapped_column(String(10), nullable=False)
    warehouse_code: Mapped[str] = mapped_column(String(10), nullable=False)
    # '' = the whole warehouse
    section_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    activity_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("budget_activities.code", ondelete="RESTRICT"), nullable=False)
    period_type: Mapped[str] = mapped_column(String(5), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    budget_value: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="manual")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sync_version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
