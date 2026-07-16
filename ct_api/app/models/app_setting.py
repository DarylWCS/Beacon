from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin

# Well-known key for the UI-designated ClickHouse connection that stores events.
EVENT_CH_KEY = "event_clickhouse_connection_id"


class AppSetting(Base, TimestampMixin):
    """Key-value store for global singleton settings (one row per key)."""
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
