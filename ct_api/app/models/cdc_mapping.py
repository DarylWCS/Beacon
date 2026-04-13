from sqlalchemy import String, Boolean, ForeignKey, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, gen_uuid


class CDCMapping(Base, TimestampMixin):
    __tablename__ = "cdc_mappings"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    source_table: Mapped[str] = mapped_column(String(100), nullable=False)
    source_schema: Mapped[str] = mapped_column(String(100), nullable=False)
    operations: Mapped[list] = mapped_column(JSON, nullable=False)  # ["INSERT", "UPDATE", "DELETE"]
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    computed_fields: Mapped[list] = mapped_column(JSON, default=list)  # [{target_field, expression}]
    lookups: Mapped[list] = mapped_column(JSON, default=list)  # [{lookup_schema, lookup_table, join_columns, field_mappings}]
    change_columns: Mapped[list] = mapped_column(JSON, default=list)  # columns that must change for UPDATE to fire
    row_filter: Mapped[str] = mapped_column(String(500), default="")  # expression evaluated against row data
    trigger_field: Mapped[str | None] = mapped_column(String(100), nullable=True, default=None)
    trigger_from: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    trigger_to: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str] = mapped_column(String(500), default="")

    field_mappings: Mapped[list["FieldMapping"]] = relationship(
        back_populates="cdc_mapping",
        cascade="all, delete-orphan",
        order_by="FieldMapping.id",
    )


class FieldMapping(Base):
    __tablename__ = "field_mappings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    cdc_mapping_id: Mapped[str] = mapped_column(ForeignKey("cdc_mappings.id", ondelete="CASCADE"))
    source_column: Mapped[str] = mapped_column(String(100), nullable=False)
    target_field: Mapped[str] = mapped_column(String(100), nullable=False)
    transform: Mapped[str | None] = mapped_column(Text, nullable=True)

    cdc_mapping: Mapped["CDCMapping"] = relationship(back_populates="field_mappings")
