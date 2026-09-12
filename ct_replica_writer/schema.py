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

# Metadata columns the writers add to every mapped row.
RAW_META = ("_op", "_commitseq", "_intentseq", "_captured_at")
CURRENT_META = ("_commitseq", "is_deleted", "_captured_at")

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


def _order_by(feed: Feed, *extra: str) -> str:
    keys = [_q(c) for c in feed.primary_key_columns] + [_q(e) for e in extra]
    return "(" + ", ".join(keys) + ")"


# Views are CREATE OR REPLACE, not IF NOT EXISTS: ClickHouse expands a view's SELECT *
# into a fixed column list when the view is created, so a column added to the table
# later is invisible through the view until it is recreated. Replacing on every
# ensure() is metadata-only and keeps v_/vh_ in step with drift ALTERs.
def build_raw_ddl(feed: Feed) -> list[str]:
    db = _q(feed.target_schema)
    table = f"{db}.{_q(raw_table(feed))}"
    cols = column_defs(feed) + [
        "`_op` LowCardinality(String)",
        "`_commitseq` UInt128",
        "`_intentseq` UInt128",
        "`_captured_at` DateTime64(3)",
        "`_ingested_at` DateTime DEFAULT now()",
    ]
    ttl = (
        f"\nTTL toDateTime(`_captured_at`) + INTERVAL {int(feed.retention_months)} MONTH"
        if feed.retention_months
        else ""
    )
    create = (
        f"CREATE TABLE IF NOT EXISTS {table} (\n  " + ",\n  ".join(cols) + "\n)\n"
        f"ENGINE = MergeTree\n"
        f"PARTITION BY toYYYYMM(`_captured_at`)\n"
        f"ORDER BY {_order_by(feed, '_commitseq', '_intentseq')}"
        f"{ttl}\n"
        f"SETTINGS non_replicated_deduplication_window = {DEDUP_WINDOW}"
    )
    view = (
        f"CREATE OR REPLACE VIEW {db}.{_q(history_view(feed))} AS\n"
        f"SELECT * FROM {table} ORDER BY `_commitseq`, `_intentseq`"
    )
    return [create, view]


def build_current_ddl(feed: Feed) -> list[str]:
    db = _q(feed.target_schema)
    table = f"{db}.{_q(current_table(feed))}"
    cols = column_defs(feed) + [
        "`_commitseq` UInt128",
        "`is_deleted` UInt8 DEFAULT 0",
        "`_captured_at` DateTime64(3)",
    ]
    create = (
        f"CREATE TABLE IF NOT EXISTS {table} (\n  " + ",\n  ".join(cols) + "\n)\n"
        f"ENGINE = ReplacingMergeTree(`_commitseq`)\n"
        f"ORDER BY {_order_by(feed)}\n"
        f"SETTINGS non_replicated_deduplication_window = {DEDUP_WINDOW}"
    )
    view = (
        f"CREATE OR REPLACE VIEW {db}.{_q(current_view(feed))} AS\n"
        f"SELECT * EXCEPT (`_commitseq`, `_captured_at`, `is_deleted`)\n"
        f"FROM {table} FINAL\n"
        f"WHERE `is_deleted` = 0"
    )
    return [create, view]


def build_add_column(feed: Feed, table: str, col) -> str:
    return (
        f"ALTER TABLE {_q(feed.target_schema)}.{_q(table)} "
        f"ADD COLUMN IF NOT EXISTS {_q(col.target_column)} {column_type(feed, col)}"
    )
