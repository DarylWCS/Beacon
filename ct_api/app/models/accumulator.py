from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Accumulator(Base, TimestampMixin):
    """A measure: one aggregate of one column from one source, with a filter.

    On save it becomes the ClickHouse view ct_reporting.kv_<id> (see app/metrics/ddl.py
    and builder.py), which Beacon's GET /values and Power BI both read. A measure that a
    metric uses is pre-aggregated into ct_metric.agg_<id> behind the same view.
    (Historical name kept for the table and the /accumulators API path.)
    """
    __tablename__ = "accumulators"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # COUNT SUM AVG MIN MAX LAST DISTINCT

    # --- source -------------------------------------------------------------------
    # 'event': event_sources over ct_events.<type>_raw; 'view': a ct_reporting dv_/rv_ view.
    source_kind: Mapped[str] = mapped_column(
        String(10), nullable=False, default="event", server_default=text("'event'"))
    event_sources: Mapped[list] = mapped_column(JSON, default=list)  # [{event_type, field}]
    source_view: Mapped[str | None] = mapped_column(String(100), nullable=True)
    value_column: Mapped[str | None] = mapped_column(String(100), nullable=True)
    time_column: Mapped[str] = mapped_column(
        String(100), nullable=False, default="timestamp", server_default=text("'timestamp'"))
    detail_level: Mapped[str] = mapped_column(
        String(4), nullable=False, default="1h", server_default=text("'1h'"))
    is_snapshot: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"))

    filter: Mapped[str] = mapped_column(String(500), default="")  # ClickHouse predicate (metrics/predicate.py)
    # [{"field": <source column>, "as": <conformed name>}]; a plain string is {"field": s}
    group_by: Mapped[list] = mapped_column(JSON, default=list)

    # --- pre-aggregation ------------------------------------------------------------
    # None = automatic (on when any metric uses the measure); True / False = forced.
    preaggregate: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    refresh_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = 2, or 60 for a Date source

    # --- build state ------------------------------------------------------------------
    build_status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="draft", server_default=text("'draft'"))
    build_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    built_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)  # 'view' | 'preagg'

    # --- metadata -----------------------------------------------------------------------
    owner: Mapped[str | None] = mapped_column(String(100), nullable=True)
    definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    standard_ref: Mapped[str | None] = mapped_column(String(20), nullable=True)  # e.g. M-073
    definition_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1"))
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
