from sqlalchemy import String, ForeignKey, DateTime, JSON, func
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base


class Entity(Base):
    __tablename__ = "entities"

    tracker_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("entity_trackers.id", ondelete="CASCADE"),
        primary_key=True,
    )
    entity_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[str] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[str] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
