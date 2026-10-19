from datetime import datetime

from sqlalchemy import String, Boolean, Integer, JSON, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, gen_uuid


class ApiClient(Base, TimestampMixin):
    """A registered API client (application) of ct-query, with hashed key,
    scope allowlist, and per-client limits."""
    __tablename__ = "api_clients"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    key_prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # JSON list of scope strings: "dataset:<name>", "dataset:*", "sql", "odata:..."
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    max_result_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=100_000)
    # ct-odata settings (alembic 019): rows per page, widest date window on a detail
    # set, and the database its entity sets are read from.
    odata_page_size: Mapped[int] = mapped_column(Integer, nullable=False, default=10_000)
    max_window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=92)
    tenant_db: Mapped[str] = mapped_column(String(100), nullable=False, default="ct_reporting")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
