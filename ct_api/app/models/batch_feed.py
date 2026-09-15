from sqlalchemy import String, Boolean, Integer, BigInteger, ForeignKey, JSON, Text, DateTime, CheckConstraint, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime
from app.models.base import Base, TimestampMixin, gen_uuid


class BatchFeed(Base, TimestampMixin):
    __tablename__ = "batch_feeds"
    __table_args__ = (
        UniqueConstraint("name", name="batch_feeds_name_key"),
        CheckConstraint(
            "load_mode in ('full_refresh','incremental','snapshot_append','cdc')",
            name="batch_feeds_load_mode_check",
        ),
        CheckConstraint(
            "load_mode <> 'incremental' or watermark_column is not null",
            name="batch_feeds_incremental_watermark_check",
        ),
        # cdc feeds are driven by the CDC poller, not cron; everything else needs a schedule.
        CheckConstraint(
            "load_mode = 'cdc' or schedule_cron is not null",
            name="batch_feeds_cdc_schedule_check",
        ),
        # cdc replicas land in ClickHouse and need a sorting key for the _current table.
        # Postgres-only: cardinality() has no SQLite equivalent, and primary_key_columns
        # is a JSON column there (see the with_variant above). The tests create this table
        # in SQLite, so the constraint is emitted for Postgres alone -- the rule is also
        # enforced in check_load_mode_rules, which runs on every create and update.
        CheckConstraint(
            "load_mode <> 'cdc' or (target_type = 'clickhouse' and cardinality(primary_key_columns) > 0)",
            name="batch_feeds_cdc_target_check",
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    target_type: Mapped[str] = mapped_column(String(50), nullable=False, default="postgres", server_default=text("'postgres'"))
    target_config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    target_schema: Mapped[str] = mapped_column(String(100), nullable=False)
    target_table: Mapped[str] = mapped_column(String(100), nullable=False)
    load_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    watermark_column: Mapped[str | None] = mapped_column(String(100), nullable=True)
    snapshot_date_column: Mapped[str | None] = mapped_column(String(100), nullable=True)
    watermark_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    primary_key_columns: Mapped[list[str]] = mapped_column(
        ARRAY(Text).with_variant(JSON, "sqlite"), nullable=False, default=list
    )
    # Nullable: cdc feeds are driven by the CDC poller, not cron, and carry NULL here --
    # which is exactly what batch_feeds_cdc_schedule_check above permits.
    schedule_cron: Mapped[str | None] = mapped_column(String(100), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    batch_size: Mapped[int] = mapped_column(Integer, nullable=False, default=5000)
    auto_create_target: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # cdc only: write the append-only <table>_raw history table (False for flat reference tables)
    keep_history: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    # cdc only: TTL on <table>_raw in months; NULL keeps history forever
    retention_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("connections.id", ondelete="RESTRICT"), nullable=True
    )
    target_connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("connections.id", ondelete="RESTRICT"), nullable=True
    )

    columns: Mapped[list["BatchFeedColumn"]] = relationship(
        back_populates="feed",
        cascade="all, delete-orphan",
        order_by="BatchFeedColumn.ordinal",
    )
    runs: Mapped[list["BatchFeedRun"]] = relationship(
        back_populates="feed",
        cascade="all, delete-orphan",
        order_by="BatchFeedRun.started_at.desc()",
    )


class BatchFeedColumn(Base):
    __tablename__ = "batch_feed_columns"
    __table_args__ = (
        UniqueConstraint("feed_id", "target_column", name="batch_feed_columns_feed_target_key"),
        UniqueConstraint("feed_id", "ordinal", name="batch_feed_columns_feed_ordinal_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    feed_id: Mapped[str] = mapped_column(ForeignKey("batch_feeds.id", ondelete="CASCADE"))
    source_column: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    target_column: Mapped[str] = mapped_column(String(200), nullable=False)
    target_type: Mapped[str] = mapped_column(String(100), nullable=False)
    transform: Mapped[str | None] = mapped_column(Text, nullable=True)
    nullable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_primary_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)

    feed: Mapped["BatchFeed"] = relationship(back_populates="columns")


class BatchFeedRun(Base):
    __tablename__ = "batch_feed_runs"
    __table_args__ = (
        CheckConstraint(
            "status in ('running','success','failed','cancelled')",
            name="batch_feed_runs_status_check",
        ),
        CheckConstraint(
            "triggered_by in ('schedule','manual','api')",
            name="batch_feed_runs_triggered_by_check",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    feed_id: Mapped[str] = mapped_column(ForeignKey("batch_feeds.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    rows_read: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default=text("0"))
    rows_written: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default=text("0"))
    watermark_before: Mapped[str | None] = mapped_column(Text, nullable=True)
    watermark_after: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_by: Mapped[str] = mapped_column(String(20), nullable=False)
    config_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'"))

    feed: Mapped["BatchFeed"] = relationship(back_populates="runs")
