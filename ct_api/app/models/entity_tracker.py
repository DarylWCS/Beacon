from sqlalchemy import String, Boolean, JSON, DateTime, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, gen_uuid


class EntityTracker(Base, TimestampMixin):
    __tablename__ = "entity_trackers"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    # Deprecated. Kept for backwards compatibility. Use key_fields instead.
    key_field: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    key_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    key_separator: Mapped[str] = mapped_column(String(10), nullable=False, default=":")
    group_by: Mapped[list] = mapped_column(JSON, default=list)
    lifecycle_events: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    timing_metrics: Mapped[list] = mapped_column(JSON, default=list)
    output_event_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    columns: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str] = mapped_column(String(500), default="")


class EntityState(Base):
    __tablename__ = "entity_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tracker_id: Mapped[str] = mapped_column(ForeignKey("entity_trackers.id", ondelete="CASCADE"))
    entity_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    event_name: Mapped[str] = mapped_column(String(100), nullable=False)
    event_timestamp: Mapped[str] = mapped_column(DateTime(timezone=True), nullable=False)
    dimensions: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(DateTime(timezone=True), server_default=func.now())
