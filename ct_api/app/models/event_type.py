from sqlalchemy import String, ForeignKey, Boolean, JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, gen_uuid


class EventType(Base, TimestampMixin):
    __tablename__ = "event_types"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")

    enable_current_table: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # JSON on SQLite (tests), JSONB on Postgres (prod). Python default keeps ORM
    # inserts valid without a server_default (the live column default is set by the
    # direct ALTER in deployment).
    current_entity_key: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )
    current_version_field: Mapped[str | None] = mapped_column(String(100), nullable=True)

    fields: Mapped[list["EventField"]] = relationship(
        back_populates="event_type",
        cascade="all, delete-orphan",
        order_by="EventField.id",
    )


class EventField(Base):
    __tablename__ = "event_fields"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_type_id: Mapped[str] = mapped_column(ForeignKey("event_types.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # string, number, boolean, date

    event_type: Mapped["EventType"] = relationship(back_populates="fields")
