"""Replica tables and views for a cdc feed: <t>_raw, vh_<t>, <t>_current, v_<t>.

The DDL builders below are a copy of ct_replica_writer/schema.py (decision D2): the
ct-api image cannot see the writer's folder, and the writers keep building their own
tables until they are switched to this generator. tests/test_replica_generator_parity.py
renders the same feeds through both and fails if they ever differ. Change both together.

`build()` repeats the writer's ensure() order: database, table, the drift ALTERs for
columns added to the mapping later, then the views (ClickHouse fixes a view's column
list when it is created, so views go after the table has every column).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.schema.generators import Statement

# ---------------------------------------------------------------- copied from the writer
# (ct_replica_writer/loader.py Feed/Column and ct_replica_writer/schema.py; keep in step)


@dataclass(frozen=True)
class Column:
    source_column: str
    target_column: str
    target_type: str
    transform: str | None = None
    nullable: bool = True


@dataclass(frozen=True)
class Feed:
    id: str
    name: str
    target_schema: str
    target_table: str
    primary_key_columns: tuple[str, ...]
    keep_history: bool
    retention_months: int | None
    target_connection_id: str | None = None
    columns: tuple[Column, ...] = field(default_factory=tuple)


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
    "TIME": "String",
    "TIMESTAMP": "DateTime64(3)",
    "TIMESTAMPTZ": "DateTime64(3, 'UTC')",
    "DOUBLE PRECISION": "Float64",
    "REAL": "Float64",
    "FLOAT": "Float64",
}

_DECIMAL_RE = re.compile(r"^\s*(?:NUMERIC|DECIMAL)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)\s*$", re.IGNORECASE)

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
    nullable = col.nullable and col.target_column not in feed.primary_key_columns
    return _to_clickhouse_type(col.target_type, nullable)


def column_defs(feed: Feed) -> list[str]:
    return [f"{_q(c.target_column)} {column_type(feed, c)}" for c in feed.columns]


def _mapped(feed: Feed) -> set[str]:
    return {c.target_column for c in feed.columns}


def meta_defs(feed: Feed, ddl: dict[str, str]) -> list[tuple[str, str]]:
    mapped = _mapped(feed)
    return [(name, t) for name, t in ddl.items() if name not in mapped]


def _meta_col_defs(feed: Feed, ddl: dict[str, str]) -> list[str]:
    return [f"{_q(n)} {t}" for n, t in meta_defs(feed, ddl)]


def _all_column_defs(feed: Feed, ddl: dict[str, str]) -> list[str]:
    rest = {k: v for k, v in ddl.items() if k != TENANT_COLUMN}
    return _meta_col_defs(feed, _TENANT_ONLY) + column_defs(feed) + _meta_col_defs(feed, rest)


def _order_by(feed: Feed, *extra: str) -> str:
    lead = [TENANT_COLUMN] if TENANT_COLUMN not in _mapped(feed) else []
    keys = [_q(c) for c in lead + list(feed.primary_key_columns) + list(extra)]
    return "(" + ", ".join(keys) + ")"


def build_raw_ddl(feed: Feed) -> list[str]:
    db = _q(feed.target_schema)
    table = f"{db}.{_q(raw_table(feed))}"
    cols = _all_column_defs(feed, RAW_META_DDL)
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
    return (
        f"ALTER TABLE {_q(feed.target_schema)}.{_q(table)} "
        f"ADD COLUMN IF NOT EXISTS {_q(name)} {ddl}"
    )

# ---------------------------------------------------------------- end of the copy


def feed_from_row(row) -> Feed:
    """A writer-shaped Feed from a BatchFeed row (columns in ordinal order)."""
    cols = sorted(row.columns or [], key=lambda c: c.ordinal)
    return Feed(
        id=row.id, name=row.name, target_schema=row.target_schema, target_table=row.target_table,
        primary_key_columns=tuple(row.primary_key_columns or []), keep_history=bool(row.keep_history),
        retention_months=row.retention_months, target_connection_id=row.target_connection_id or None,
        columns=tuple(Column(source_column=c.source_column, target_column=c.target_column,
                             target_type=c.target_type, transform=c.transform,
                             nullable=bool(c.nullable)) for c in cols))


def statements(feed: Feed) -> list[Statement]:
    """The four objects (two without history), table before its view."""
    db = feed.target_schema
    cur_t, cur_v = build_current_ddl(feed)
    out = [Statement("table", db, current_table(feed), cur_t),
           Statement("view", db, current_view(feed), cur_v,
                     [f"table:{db}.{current_table(feed)}"])]
    if feed.keep_history:
        raw_t, raw_v = build_raw_ddl(feed)
        out = [Statement("table", db, raw_table(feed), raw_t),
               Statement("view", db, history_view(feed), raw_v, [f"table:{db}.{raw_table(feed)}"])] + out
    return out


def _existing_columns(ch, db: str, table: str) -> set[str]:
    return {r[0] for r in ch.query(
        "SELECT name FROM system.columns WHERE database = {d:String} AND table = {t:String}",
        {"d": db, "t": table})}


def build(ch, feed: Feed, say=lambda _: None) -> list[Statement]:
    """Create or bring up to date the feed's replica objects on `ch`, as the writer's
    ensure() does. Returns the statements for the objects it built."""
    ch.command(f"CREATE DATABASE IF NOT EXISTS {_q(feed.target_schema)}")
    stmts = statements(feed)
    pairs = [(stmts[i], stmts[i + 1]) for i in range(0, len(stmts), 2)]
    for table, view in pairs:
        ch.command(table.sql)
        existing = _existing_columns(ch, feed.target_schema, table.name)
        for col in feed.columns:
            if col.target_column not in existing:
                ch.command(build_add_column(feed, table.name, col))
                say(f"added column {col.target_column} to {feed.target_schema}.{table.name}")
        meta = RAW_META_DDL if table.name == raw_table(feed) else CURRENT_META_DDL
        stale = [(n, t) for n, t in meta_defs(feed, meta) if n not in existing]
        for name, ddl in stale:
            ch.command(build_add_meta_column(feed, table.name, name, ddl))
        if stale:
            say(f"{feed.target_schema}.{table.name} predates the current replica shape "
                f"(added {', '.join(n for n, _ in stale)}); rebuild it with scripts/rebuild_replica_tables.py")
        ch.command(view.sql)
        say(f"built {table.id} and {view.id}")
    return stmts
