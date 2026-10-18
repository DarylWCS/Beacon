"""Operating parameters (app/parameters): the master copy of ct_plan.parameter_values.

One value per scope, key and effective date; the value in force on a day is the one
with the latest effective_from on or before it. facility_code and carrier_code are ''
for "every facility" and "every carrier". Like budgets, a delete is soft until the
ClickHouse copy has it, writes are versioned (sync_version) and synced_at is NULL
while a write has not reached ClickHouse.
"""
from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, gen_uuid

KEY_COLUMNS = ("tenant_id", "facility_code", "carrier_code", "key", "effective_from")


class Parameter(Base, TimestampMixin):
    __tablename__ = "parameters"
    __table_args__ = (UniqueConstraint(*KEY_COLUMNS, name="parameters_natural_key"),)

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    tenant_id: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    facility_code: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    carrier_code: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    value: Mapped[str] = mapped_column(String(40), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sync_version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
