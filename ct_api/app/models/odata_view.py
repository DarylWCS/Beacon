"""Which ct_reporting views ct-odata exposes, and how (alembic 019).

One row per rv_ or dv_ view; a view with no enabled row is not served. kv_ measure
views need no row. `kind` decides the scope and the window rule: a `dimension` is read
whole, a `fact` (a dv_ view that is really a fact table) must be filtered on
`date_column` to at most the client's max_window_days, and a `detail` (an rv_ replica
view) is filtered the same way when it has a `date_column`, else read whole (reference
tables, which have no business date; amended 20 Oct 2026).
`key_columns` is the OData entity key; for an rv_ view it defaults to the sorting key of
ct_master.<t>_current. Design: docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md.
"""
from sqlalchemy import Boolean, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

KINDS = ("dimension", "fact", "detail")


class OdataView(Base, TimestampMixin):
    __tablename__ = "odata_views"

    view: Mapped[str] = mapped_column(String(200), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    date_column: Mapped[str | None] = mapped_column(String(200), nullable=True)
    key_columns: Mapped[list | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
