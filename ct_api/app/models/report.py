from sqlalchemy import JSON, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Report(Base, TimestampMixin):
    """A stored, parameterised SELECT that a Beacon table card shows (app/reports).

    `system` reports ship with the product (app/reports/seed.py), `shared` ones anyone
    may use, `private` ones only their owner. Beacon has no login yet (atlas/deps.py), so
    `private` is recorded now and enforced for real once it does.
    """
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(60), nullable=False, default="General")
    # The SELECT. May use {name:Type} placeholders for criteria declared without a column.
    sql: Mapped[str] = mapped_column(Text, nullable=False)
    # [{name, label, type, required, default, column, options, options_sql, help}]
    params: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # [{k, label, format, align}] -- learned from the query, labels/format editable
    columns: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # {column, dir}
    default_sort: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    row_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    visibility: Mapped[str] = mapped_column(String(10), nullable=False, default="shared")
    owner: Mapped[str | None] = mapped_column(String(100), nullable=True)
