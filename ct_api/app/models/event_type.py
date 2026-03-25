from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, gen_uuid


class EventType(Base, TimestampMixin):
    __tablename__ = "event_types"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")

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
