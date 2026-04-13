from sqlalchemy import String, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, gen_uuid


class Accumulator(Base, TimestampMixin):
    __tablename__ = "accumulators"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # COUNT, SUM, AVG, MIN, MAX, LAST, RATE, DISTINCT
    event_sources: Mapped[list] = mapped_column(JSON, default=list)  # [{event_type, field}]
    filter: Mapped[str] = mapped_column(String(500), default="")
    group_by: Mapped[list] = mapped_column(JSON, default=list)
