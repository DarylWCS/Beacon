from sqlalchemy import String, JSON, Boolean, text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, gen_uuid


class Accumulator(Base, TimestampMixin):
    """A measure: an aggregate over event fields, evaluated at query time in ClickHouse
    by GET /values. (Historical name kept for the table and API path.)"""
    __tablename__ = "accumulators"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # COUNT, SUM, AVG, MIN, MAX, LAST, RATE, DISTINCT
    event_sources: Mapped[list] = mapped_column(JSON, default=list)  # [{event_type, field}]
    filter: Mapped[str] = mapped_column(String(500), default="")  # ClickHouse predicate (metrics/predicate.py)
    group_by: Mapped[list] = mapped_column(JSON, default=list)
    # Pre-aggregate into a refreshable AggregatingMergeTree rollup (Phase 4 of the
    # measures design; column exists, nothing acts on it yet).
    preaggregate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
