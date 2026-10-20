"""The semantic catalogue the assistant reads.

This is *configuration*, not runtime state: it is bootstrapped from ClickHouse
`system.columns` plus the existing `batch_feeds` / `event_types` rows, then edited by
people in the Config UI. That is why it lives in `ct_config` beside the definitions it
describes rather than in ClickHouse.

Two deliberate type choices, both driven by `tests/conftest.py` building the test
database on SQLite from a subset of this metadata:

* every list is `JSON`, never `postgresql.ARRAY` -- ARRAY cannot compile on SQLite and
  would drop these tables out of the test subset;
* `search_text` is plain `Text`, never `TSVECTOR` -- ranking is done in Python
  (`app/ai/search.py`) so it behaves identically on both dialects. A GIN index is
  created in the lifespan for Postgres, as an accelerator only.

Sized for the end state: ~120 tables and ~10,000 columns.
"""
from sqlalchemy import (
    String, Text, Boolean, Integer, BigInteger, JSON, ForeignKey,
    UniqueConstraint, Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, gen_uuid

# How a table is read, which is what tells the assistant whether it needs FINAL.
TABLE_KINDS = (
    "event_raw", "event_current", "master_raw", "master_current",
    "master_view", "batch", "other",
)

# Grouping for the prompt index and for filtering catalogue search. At 120+ tables a
# flat list is unreadable; six groups of twenty is not.
DOMAINS = (
    "inbound", "outbound", "inventory", "master", "labour",
    "transport", "finance", "other",
)

COLUMN_ROLES = ("dimension", "measure", "key", "time", "meta")


class AiCatalogTable(Base, TimestampMixin):
    __tablename__ = "ai_catalog_tables"
    __table_args__ = (
        UniqueConstraint("database", "table_name", name="ai_catalog_tables_key"),
        Index("ai_catalog_tables_domain_idx", "domain"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    database: Mapped[str] = mapped_column(String(64), nullable=False)
    # `table` is reserved in enough dialects to be worth avoiding entirely
    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="other")
    domain: Mapped[str | None] = mapped_column(String(40))

    display_name: Mapped[str | None] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    business_process: Mapped[str | None] = mapped_column(Text)
    grain: Mapped[str | None] = mapped_column(Text)

    # Read rules. `needs_final` is true for every ReplacingMergeTree; `preferred_view`
    # names the v_/vh_ view that already hides FINAL and is_deleted, when one exists.
    needs_final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    preferred_view: Mapped[str | None] = mapped_column(String(160))
    entity_key: Mapped[list] = mapped_column(JSON, default=list)
    time_column: Mapped[str | None] = mapped_column(String(128))

    # 'event_type:<id>' or 'batch_feed:<id>' -- where the description came from
    source_ref: Mapped[str | None] = mapped_column(String(120))
    tags: Mapped[list] = mapped_column(JSON, default=list)
    # Excluded from search, from the prompt index, and from the SQL guard's known set
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    row_count: Mapped[int | None] = mapped_column(BigInteger)

    # Set by a human in the Config UI. The bootstrap never overwrites a verified row.
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="")

    columns: Mapped[list["AiCatalogColumn"]] = relationship(
        back_populates="table",
        cascade="all, delete-orphan",
        order_by="AiCatalogColumn.ordinal",
    )

    @property
    def qualified(self) -> str:
        return f"{self.database}.{self.table_name}"


class AiCatalogColumn(Base, TimestampMixin):
    __tablename__ = "ai_catalog_columns"
    __table_args__ = (
        UniqueConstraint("table_id", "name", name="ai_catalog_columns_key"),
        Index("ai_catalog_columns_table_idx", "table_id"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    table_id: Mapped[str] = mapped_column(
        ForeignKey("ai_catalog_tables.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    ch_type: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    description: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="dimension")

    # The rule that saves the assistant from the Nullable(String) trap: set on any
    # measure-role column whose ClickHouse type is a String, e.g. toFloat64OrNull(pick_qty).
    cast_hint: Mapped[str | None] = mapped_column(String(200))

    low_cardinality: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sample_values: Mapped[list] = mapped_column(JSON, default=list)
    # e.g. a SCCT_VALIDVALDSC field name, once that feed lands
    valid_values_ref: Mapped[str | None] = mapped_column(String(160))

    fk_table_id: Mapped[str | None] = mapped_column(String(50))
    fk_column: Mapped[str | None] = mapped_column(String(128))

    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="")

    table: Mapped["AiCatalogTable"] = relationship(back_populates="columns")


class AiGlossaryTerm(Base, TimestampMixin):
    """CSnx vocabulary. Human knowledge -- nothing derives this from the schema."""
    __tablename__ = "ai_glossary"

    term: Mapped[str] = mapped_column(String(60), primary_key=True)
    expansion: Mapped[str | None] = mapped_column(String(200))
    definition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    see_also: Mapped[list] = mapped_column(JSON, default=list)
    # Seeded definitions are inferred from column names and need a human pass before
    # the assistant repeats them as fact. Unverified terms are still searchable but are
    # rendered with a caveat in the prompt.
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Other words people use for the term ("distribution centre" for DC); edited in
    # ct-config -> Schema -> Catalogue (schema manager P11, alembic 021).
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    updated_by: Mapped[str | None] = mapped_column(String(100))


class AiQueryExample(Base, TimestampMixin):
    """Verified question -> SQL pairs.

    Alongside column descriptions these are the highest-leverage accuracy input for a
    text-to-SQL agent, which is why they are first-class rows with a verification flag
    rather than a constant in the prompt module.
    """
    __tablename__ = "ai_query_examples"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    sql: Mapped[str] = mapped_column(Text, nullable=False)
    card_type: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)

    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verified_by: Mapped[str | None] = mapped_column(String(120))
    # Set by the re-run job; a query that stops working is unverified automatically
    last_run_ok: Mapped[bool | None] = mapped_column(Boolean)

    tags: Mapped[list] = mapped_column(JSON, default=list)
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
