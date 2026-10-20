"""Event tables for an event type: ct_events.<slug>_raw, and when the type keeps a current
table, <slug>_current and the <slug>_current_mv that fills it.

The DDL builders are a copy of ct_writer/schema.py (decision D2); ct_writer keeps building
its own tables. tests/test_generator_parity.py compares the two. Change both together.
"""
from __future__ import annotations

import re

from app.schema.generators import Statement

EVENTS_DB = "ct_events"

# ---------------------------------------------------------------- copied from ct_writer/schema.py

_TYPE_MAP = {
    "string": "String",
    "number": "Float64",
    "boolean": "Bool",
    "date": "DateTime64(3)",
}

PLATFORM_COLUMNS: tuple[tuple[str, str], ...] = (
    ("tenant_id", "UInt16 DEFAULT 1"),
    ("company_code", "LowCardinality(String) DEFAULT ''"),
)

RESERVED: set[str] = {"event_id", "timestamp", "source", "data", "ingested_at",
                      *(name for name, _ in PLATFORM_COLUMNS)}

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def ch_type(field_type: str) -> str:
    return _TYPE_MAP.get(field_type, "String")


def raw_table_name(event_type: str) -> str:
    return f"{slug(event_type)}_raw"


def build_create_table_sql(database: str, table: str, fields: list[dict]) -> str:
    cols = [
        "event_id String",
        "timestamp DateTime64(3)",
        "source LowCardinality(Nullable(String))",
        *(f"{name} {typ}" for name, typ in PLATFORM_COLUMNS),
    ]
    for f in fields:
        if slug(f["name"]) in RESERVED:
            continue
        cols.append(f"{slug(f['name'])} Nullable({ch_type(f['type'])})")
    cols.append("data String")
    cols.append("ingested_at DateTime DEFAULT now()")
    cols_sql = ",\n    ".join(cols)
    return (
        f"CREATE TABLE IF NOT EXISTS {database}.{table} (\n    {cols_sql}\n)\n"
        f"ENGINE = ReplacingMergeTree(ingested_at)\n"
        f"PARTITION BY toYYYYMM(timestamp)\n"
        f"ORDER BY (event_id)"
    )


def build_alter_add_column_sql(database: str, table: str, name: str, field_type: str) -> str:
    return (
        f"ALTER TABLE {database}.{table} "
        f"ADD COLUMN IF NOT EXISTS {slug(name)} Nullable({ch_type(field_type)})"
    )


def build_alter_platform_columns_sql(database: str, table: str, existing: set[str]) -> list[str]:
    out, after = [], "source"
    for name, typ in PLATFORM_COLUMNS:
        if name not in existing:
            out.append(f"ALTER TABLE {database}.{table} ADD COLUMN IF NOT EXISTS {name} {typ} AFTER {after}")
        after = name
    return out


def field_columns(fields: list[dict]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for f in fields:
        s = slug(f["name"])
        if s in RESERVED:
            continue
        out.append((s, ch_type(f["type"])))
    return out


def current_table_name(event_type: str) -> str:
    return f"{slug(event_type)}_current"


def current_mv_name(event_type: str) -> str:
    return f"{slug(event_type)}_current_mv"


def _version_expr(version_field: str | None, default_expr: str) -> str:
    return slug(version_field) if version_field else default_expr


def build_create_current_table_sql(database: str, event_type: str, fields: list[dict],
                                   entity_key: list[str]) -> str:
    table = current_table_name(event_type)
    cols = ["tenant_id UInt16", "company_code LowCardinality(String)"]
    cols += [f"{name} Nullable({typ})" for name, typ in field_columns(fields)]
    cols.append("version DateTime64(3)")
    cols_sql = ",\n    ".join(cols)
    order = ", ".join(["tenant_id"] + [slug(k) for k in entity_key])
    return (
        f"CREATE TABLE IF NOT EXISTS {database}.{table} (\n    {cols_sql}\n)\n"
        f"ENGINE = ReplacingMergeTree(version)\n"
        f"ORDER BY ({order})\n"
        f"SETTINGS allow_nullable_key = 1"
    )


def build_current_mv_sql(database: str, event_type: str, fields: list[dict],
                         version_field: str | None) -> str:
    mv = current_mv_name(event_type)
    target = current_table_name(event_type)
    raw = raw_table_name(event_type)
    names = ", ".join(["tenant_id", "company_code"] + [name for name, _ in field_columns(fields)])
    version = _version_expr(version_field, "now()")
    return (
        f"CREATE MATERIALIZED VIEW IF NOT EXISTS {database}.{mv}\n"
        f"TO {database}.{target} AS\n"
        f"SELECT {names}, {version} AS version\n"
        f"FROM {database}.{raw}"
    )


def build_current_backfill_sql(database: str, event_type: str, fields: list[dict],
                               version_field: str | None) -> str:
    target = current_table_name(event_type)
    raw = raw_table_name(event_type)
    names = ", ".join(["tenant_id", "company_code"] + [name for name, _ in field_columns(fields)])
    version = _version_expr(version_field, "ingested_at")
    return (
        f"INSERT INTO {database}.{target}\n"
        f"SELECT {names}, {version} AS version\n"
        f"FROM {database}.{raw}"
    )

# ---------------------------------------------------------------- end of the copy


def fields_of(et) -> list[dict]:
    return [{"name": f.name, "type": f.type} for f in (et.fields or [])]


def statements(et, database: str = EVENTS_DB) -> list[Statement]:
    fields = fields_of(et)
    raw = raw_table_name(et.name)
    out = [Statement("table", database, raw, build_create_table_sql(database, raw, fields))]
    key = list(et.current_entity_key or [])
    if et.enable_current_table and key:
        cur = current_table_name(et.name)
        out += [Statement("table", database, cur,
                          build_create_current_table_sql(database, et.name, fields, key)),
                Statement("materialized_view", database, current_mv_name(et.name),
                          build_current_mv_sql(database, et.name, fields, et.current_version_field),
                          [f"table:{database}.{cur}", f"table:{database}.{raw}"])]
    return out


def build(ch, et, database: str = EVENTS_DB, say=lambda _: None) -> list[Statement]:
    """What ct_writer does for a type: the raw table and its drift ALTERs, then the current
    table and its MV, back-filling a current table that did not exist before."""
    ch.command(f"CREATE DATABASE IF NOT EXISTS {database}")
    stmts = statements(et, database)
    fields = fields_of(et)
    raw = stmts[0]
    ch.command(raw.sql)
    existing = {r[0] for r in ch.query(
        "SELECT name FROM system.columns WHERE database = {d:String} AND table = {t:String}",
        {"d": database, "t": raw.name})}
    for sql in build_alter_platform_columns_sql(database, raw.name, existing):
        ch.command(sql)
    for f in fields:
        if slug(f["name"]) not in existing and slug(f["name"]) not in RESERVED:
            ch.command(build_alter_add_column_sql(database, raw.name, f["name"], f["type"]))
    if len(stmts) > 1:
        cur, mv = stmts[1], stmts[2]
        newly = not ch.query("SELECT 1 FROM system.tables WHERE database = {d:String} AND name = {t:String}",
                             {"d": database, "t": cur.name})
        ch.command(cur.sql)
        ch.command(mv.sql)
        if newly:
            ch.command(build_current_backfill_sql(database, et.name, fields, et.current_version_field))
            say(f"back-filled {database}.{cur.name}")
    say(f"built the event objects of {et.name}")
    return stmts
