"""DDL builders for replica tables. Pure functions, no I/O.

Type mapping and quoting are copied from ct_batch/sinks/clickhouse.py -- each service is
its own Docker build context, so shared code is duplicated (cf. slug() in ct_router and
ct_writer). Keep the two in step.
"""

import re

from loader import Feed

# DB2 / Postgres-style type names -> ClickHouse types.
_TYPE_MAP = {
    "TEXT": "String",
    "VARCHAR": "String",
    "CHAR": "String",
    "CLOB": "String",
    "INTEGER": "Int32",
    "INT": "Int32",
    "SMALLINT": "Int16",
    "BIGINT": "Int64",
    "BOOLEAN": "Bool",
    "DATE": "Date",
    "TIME": "String",  # ClickHouse has no time-of-day type
    "TIMESTAMP": "DateTime64(3)",
    "TIMESTAMPTZ": "DateTime64(3, 'UTC')",
    "DOUBLE PRECISION": "Float64",
    "REAL": "Float64",
    "FLOAT": "Float64",
}

_DECIMAL_RE = re.compile(r"^\s*(?:NUMERIC|DECIMAL)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)\s*$", re.IGNORECASE)

# Metadata columns the writers add to every mapped row, in insert order, with the DDL for
# each. `tenant_id` leads both the column list and the sorting key: the POC is
# single-tenant (every row is written with tenant 1) but a constant key prefix costs
# nothing now and saves rebuilding every replica table when a second tenant arrives.
#
# `_ingested_at` is in the DDL but not in RAW_META on purpose -- ClickHouse fills it from
# the column DEFAULT, so the writer never sends it.
TENANT_COLUMN = "tenant_id"
TENANT_DDL = "UInt16 DEFAULT 1"
_TENANT_ONLY = {TENANT_COLUMN: TENANT_DDL}

RAW_META_DDL = {
    TENANT_COLUMN: TENANT_DDL,
    "_op": "LowCardinality(String)",
    "_commitseq": "UInt128",
    "_intentseq": "UInt128",
    "_commit_ts": "DateTime64(3)",
    "_captured_at": "DateTime64(3)",
    "_ingested_at": "DateTime DEFAULT now()",
}
CURRENT_META_DDL = {
    TENANT_COLUMN: TENANT_DDL,
    "_commitseq": "UInt128",
    "is_deleted": "UInt8 DEFAULT 0",
    "_commit_ts": "DateTime64(3)",
    "_captured_at": "DateTime64(3)",
}

RAW_META = (TENANT_COLUMN, "_op", "_commitseq", "_intentseq", "_commit_ts", "_captured_at")
CURRENT_META = (TENANT_COLUMN, "_commitseq", "is_deleted", "_commit_ts", "_captured_at")

DEDUP_WINDOW = 1000


def _to_clickhouse_type(t: str, nullable: bool) -> str:
    head = t.strip()
    m = _DECIMAL_RE.match(head)
    if m:
        base = f"Decimal({m.group(1)}, {m.group(2)})"
    else:
        base = _TYPE_MAP.get(head.upper(), "String")
    return f"Nullable({base})" if nullable else base


def _q(ident: str) -> str:
    """Backtick-quote a ClickHouse identifier, doubling any embedded backticks."""
    return "`" + ident.replace("`", "``") + "`"


def raw_table(feed: Feed) -> str:
    return f"{feed.target_table}_raw"


def current_table(feed: Feed) -> str:
    return f"{feed.target_table}_current"


def history_view(feed: Feed) -> str:
    return f"vh_{feed.target_table}"


def current_view(feed: Feed) -> str:
    return f"v_{feed.target_table}"


def column_type(feed: Feed, col) -> str:
    # Key columns are the sorting key and must never be Nullable, whatever the source says.
    nullable = col.nullable and col.target_column not in feed.primary_key_columns
    return _to_clickhouse_type(col.target_type, nullable)


def column_defs(feed: Feed) -> list[str]:
    return [f"{_q(c.target_column)} {column_type(feed, c)}" for c in feed.columns]


def _mapped(feed: Feed) -> set[str]:
    return {c.target_column for c in feed.columns}


def meta_defs(feed: Feed, ddl: dict[str, str]) -> list[tuple[str, str]]:
    """The (name, type) metadata columns this feed needs, skipping any name the source
    itself maps.

    A source table with its own `tenant_id` column keeps its own values: the column is
    the mapping's, and neither the DDL nor the writer touches it.
    """
    mapped = _mapped(feed)
    return [(name, t) for name, t in ddl.items() if name not in mapped]


def meta_columns(feed: Feed, names: tuple[str, ...]) -> list[str]:
    """The metadata column names the sink should send for this feed, same rule."""
    mapped = _mapped(feed)
    return [n for n in names if n not in mapped]


def _meta_col_defs(feed: Feed, ddl: dict[str, str]) -> list[str]:
    return [f"{_q(n)} {t}" for n, t in meta_defs(feed, ddl)]


def _all_column_defs(feed: Feed, ddl: dict[str, str]) -> list[str]:
    """tenant first, then the source columns, then the remaining plumbing."""
    rest = {k: v for k, v in ddl.items() if k != TENANT_COLUMN}
    return _meta_col_defs(feed, _TENANT_ONLY) + column_defs(feed) + _meta_col_defs(feed, rest)


def _order_by(feed: Feed, *extra: str) -> str:
    """Sorting key: tenant, then the source primary key, then any extra columns.

    `tenant_id` is dropped from the lead only when the source maps a column of that name
    itself, in which case the mapping decides where it belongs.
    """
    lead = [TENANT_COLUMN] if TENANT_COLUMN not in _mapped(feed) else []
    keys = [_q(c) for c in lead + list(feed.primary_key_columns) + list(extra)]
    return "(" + ", ".join(keys) + ")"


# Views are CREATE OR REPLACE, not IF NOT EXISTS: ClickHouse expands a view's SELECT *
# into a fixed column list when the view is created, so a column added to the table
# later is invisible through the view until it is recreated. Replacing on every
# ensure() is metadata-only and keeps v_/vh_ in step with drift ALTERs.
def build_raw_ddl(feed: Feed) -> list[str]:
    db = _q(feed.target_schema)
    table = f"{db}.{_q(raw_table(feed))}"
    cols = _all_column_defs(feed, RAW_META_DDL)
    # Partition and TTL run off `_commit_ts` -- when DB2 committed the change, read from
    # the IBMSNAP_UOW join -- not off `_captured_at`, which is only when the poller saw
    # it. Catching up after an outage, or seeding, would otherwise pile months of history
    # into the partition for the day it was read and expire it all on the same day.
    ttl = (
        f"\nTTL toDateTime(`_commit_ts`) + INTERVAL {int(feed.retention_months)} MONTH"
        if feed.retention_months
        else ""
    )
    # Expired history goes a whole monthly part at a time instead of being rewritten row
    # by row (the partition is the commit month). Cloud's _raw tables already had it; it
    # joined the design on 2026-10-20 (schema manager, aligning the dev container).
    drop_parts = ", ttl_only_drop_parts = 1" if feed.retention_months else ""
    create = (
        f"CREATE TABLE IF NOT EXISTS {table} (\n  " + ",\n  ".join(cols) + "\n)\n"
        f"ENGINE = MergeTree\n"
        f"PARTITION BY toYYYYMM(`_commit_ts`)\n"
        f"ORDER BY {_order_by(feed, '_commitseq', '_intentseq')}"
        f"{ttl}\n"
        f"SETTINGS non_replicated_deduplication_window = {DEDUP_WINDOW}{drop_parts}"
    )
    view = (
        f"CREATE OR REPLACE VIEW {db}.{_q(history_view(feed))} AS\n"
        f"SELECT * FROM {table} ORDER BY `_commitseq`, `_intentseq`"
    )
    return [create, view]


def build_current_ddl(feed: Feed) -> list[str]:
    db = _q(feed.target_schema)
    table = f"{db}.{_q(current_table(feed))}"
    cols = _all_column_defs(feed, CURRENT_META_DDL)
    # ReplacingMergeTree(version, is_deleted): with the second argument ClickHouse drops
    # a key whose winning row is a delete, so FINAL answers correctly on its own and
    # OPTIMIZE ... FINAL CLEANUP can reclaim the tombstones. The `is_deleted = 0` filter
    # in v_ is then belt and braces rather than the only thing hiding a deleted row.
    create = (
        f"CREATE TABLE IF NOT EXISTS {table} (\n  " + ",\n  ".join(cols) + "\n)\n"
        f"ENGINE = ReplacingMergeTree(`_commitseq`, `is_deleted`)\n"
        f"ORDER BY {_order_by(feed)}\n"
        f"SETTINGS non_replicated_deduplication_window = {DEDUP_WINDOW}"
    )
    view = (
        f"CREATE OR REPLACE VIEW {db}.{_q(current_view(feed))} AS\n"
        f"SELECT * EXCEPT (`_commitseq`, `_commit_ts`, `_captured_at`, `is_deleted`)\n"
        f"FROM {table} FINAL\n"
        f"WHERE `is_deleted` = 0"
    )
    return [create, view]


def build_add_column(feed: Feed, table: str, col) -> str:
    return (
        f"ALTER TABLE {_q(feed.target_schema)}.{_q(table)} "
        f"ADD COLUMN IF NOT EXISTS {_q(col.target_column)} {column_type(feed, col)}"
    )


def build_add_meta_column(feed: Feed, table: str, name: str, ddl: str) -> str:
    """ALTER for a plumbing column missing from a table built by an older writer.

    It cannot fix the sorting key or the engine -- only a rebuild does that -- but it
    keeps inserts working instead of crash-looping until the rebuild happens.
    """
    return (
        f"ALTER TABLE {_q(feed.target_schema)}.{_q(table)} "
        f"ADD COLUMN IF NOT EXISTS {_q(name)} {ddl}"
    )
