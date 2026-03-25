from sqlalchemy import String, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class Metric(Base, TimestampMixin):
    __tablename__ = "metrics"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")
    formula: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), default="")
    thresholds: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {red, amber, green}
    tags: Mapped[list] = mapped_column(JSON, default=list)  # tag IDs
    benchmarks: Mapped[list] = mapped_column(JSON, default=list)  # [{name, value, description}]
