from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin

# Well-known key for the UI-designated ClickHouse connection that stores events.
EVENT_CH_KEY = "event_clickhouse_connection_id"

# Well-known key for the UI-designated read-only ClickHouse connection used by
# ct-query. When unset, ct-query falls back to the event connection.
QUERY_CH_KEY = "query_clickhouse_connection_id"

# Well-known key for the ClickHouse connection ct-odata reads data with. It must sign in
# as a reader registered to one tenant; there is no fallback (a service account such as
# `default` reads every tenant).
ODATA_CH_KEY = "odata_clickhouse_connection_id"

# Well-known key for the DB2 connection cdc-service polls. When unset, the service
# falls back to its DB2_DSN environment variable.
CDC_SOURCE_KEY = "cdc_source_connection_id"


class AppSetting(Base, TimestampMixin):
    """Key-value store for global singleton settings (one row per key)."""
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
