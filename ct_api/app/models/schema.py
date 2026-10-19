"""The ClickHouse schema manager's registry (alembic 020).

`schema_objects` is the design of record: one row per ClickHouse object, hand-written
(DDL in a file under clickhouse/schema/) or generated (DDL from configuration by a
generator in ct-api). `schema_targets` are the ClickHouse servers it checks and deploys
to, `schema_object_state` what the last check found on each. Changes, apply runs and
releases are Phase 2; the catalogue domains Phase 4.
Design: docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, gen_uuid

KINDS = ("database", "table", "view", "materialized_view", "dictionary", "function",
         "role", "user", "settings_profile", "quota", "row_policy", "grant")
LAYERS = ("master", "reporting", "metric", "events", "plan", "admin", "ai")
ORIGINS = ("hand", "feed", "measure", "event", "budget", "parameter", "tenant", "service")
ENVIRONMENTS = ("development", "test", "production")
STATUSES = ("ok", "missing", "drifted", "extra")
CHANGE_STATUSES = ("draft", "review", "approved", "applied", "failed", "rolled_back")


def object_id(kind: str, database: str, name: str) -> str:
    """`view:ct_reporting.dv_item`. The kind is part of the id because server objects of
    different kinds share names (the user ct_metric_builder and its grant file)."""
    return f"{kind}:{database}.{name}"


class SchemaObject(Base, TimestampMixin):
    __tablename__ = "schema_objects"

    id: Mapped[str] = mapped_column(String(300), primary_key=True)
    database: Mapped[str] = mapped_column(String(100), nullable=False)   # `_server` for server objects
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    layer: Mapped[str] = mapped_column(String(20), nullable=False)
    origin: Mapped[str] = mapped_column(String(20), nullable=False)
    origin_ref: Mapped[str | None] = mapped_column(String(200))          # feed id, measure id, ...
    ddl_file: Mapped[str | None] = mapped_column(String(400))            # repo path, hand objects
    generator: Mapped[str | None] = mapped_column(String(200))           # dotted name, generated
    owner: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    min_ch_version: Mapped[str | None] = mapped_column(String(20))
    depends_on: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SchemaTarget(Base, TimestampMixin):
    __tablename__ = "schema_targets"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    connection_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("connections.id", ondelete="CASCADE"), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    environment: Mapped[str] = mapped_column(String(20), nullable=False)
    is_reference: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ch_version: Mapped[str | None] = mapped_column(String(40))
    schema_version: Mapped[str | None] = mapped_column(String(40))       # latest active ledger version
    ledger: Mapped[list | None] = mapped_column(JSON)                     # [[version, active]] as last read
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check: Mapped[dict | None] = mapped_column(JSON)                # counts, invariants, error
    drift_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bootstrap_status: Mapped[dict | None] = mapped_column(JSON)


class SchemaObjectState(Base):
    __tablename__ = "schema_object_state"

    target_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("schema_targets.id", ondelete="CASCADE"), primary_key=True)
    object_id: Mapped[str] = mapped_column(String(300), primary_key=True)
    exists: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    live_ddl_hash: Mapped[str | None] = mapped_column(String(32))
    expected_ddl_hash: Mapped[str | None] = mapped_column(String(32))
    live_ddl: Mapped[str | None] = mapped_column(Text)
    # Hand objects only: does the live object match its file once both are put through
    # formatQuery? NULL when it could not be compared (plan D3: 43 of 47 matched on Cloud).
    file_match: Mapped[bool | None] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SchemaChange(Base, TimestampMixin):
    __tablename__ = "schema_changes"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    migration_version: Mapped[str | None] = mapped_column(String(20), unique=True)
    migration_file: Mapped[str | None] = mapped_column(String(400))
    created_by: Mapped[str | None] = mapped_column(String(100))
    approved_by: Mapped[str | None] = mapped_column(String(100))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    objects: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class SchemaApplyRun(Base):
    __tablename__ = "schema_apply_runs"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    change_id: Mapped[str | None] = mapped_column(String(50))            # NULL for check/bootstrap
    target_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("schema_targets.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)         # check, apply, rollback, bootstrap
    direction: Mapped[str | None] = mapped_column(String(4))             # up, down
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool | None] = mapped_column(Boolean)
    output: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class SchemaRelease(Base):
    __tablename__ = "schema_releases"

    tag: Mapped[str] = mapped_column(String(40), primary_key=True)
    migration_version: Mapped[str] = mapped_column(String(20), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snapshot_file: Mapped[str | None] = mapped_column(String(400))


class CatalogDomain(Base):
    """A business domain of the assistant's catalogue (plan P12; used from Phase 4)."""
    __tablename__ = "catalog_domains"

    name: Mapped[str] = mapped_column(String(60), primary_key=True)
    description: Mapped[str | None] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_by: Mapped[str | None] = mapped_column(String(100))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CatalogDomainPattern(Base):
    """Table-name glob -> domain, first match by `position` wins; `hidden` rows are the
    patterns of tables kept out of search and the prompt (domains.yaml `hidden:`)."""
    __tablename__ = "catalog_domain_patterns"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    pattern: Mapped[str] = mapped_column(String(200), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(60))
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
