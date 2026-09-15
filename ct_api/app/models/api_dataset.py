from sqlalchemy import String, Boolean, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, gen_uuid


class ApiDataset(Base, TimestampMixin):
    """A defined (curated) dataset: a vetted SQL template with declared,
    typed parameters, served by ct-query as /v1/datasets/{name}."""
    __tablename__ = "api_datasets"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # SQL with a {db} placeholder for the database and %(param)s bind markers.
    sql_template: Mapped[str] = mapped_column(Text, nullable=False)
    # list of {"name","type","required","default"}
    params: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
