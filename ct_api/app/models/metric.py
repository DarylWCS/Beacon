from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Metric(Base, TimestampMixin):
    """What a user sees on a card: a formula over one or more measures."""
    __tablename__ = "metrics"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")
    formula: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), default="")
    thresholds: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {red, amber, green}: "<op> <number>"
    # Per-company overrides of `thresholds`: [{tenant_id, company_code, red, amber, green}].
    # A company with a row uses it; every other company uses `thresholds`.
    company_thresholds: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)  # tag IDs
    benchmarks: Mapped[list] = mapped_column(JSON, default=list)  # [{name, value, description}]

    compare_last_year: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"))
    owner: Mapped[str | None] = mapped_column(String(100), nullable=True)
    standard_ref: Mapped[str | None] = mapped_column(String(20), nullable=True)
    definition_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1"))
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
