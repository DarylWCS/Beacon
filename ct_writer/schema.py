"""Pure helpers: field-type mapping, CREATE/ALTER SQL, and event->row mapping.

No I/O. The ClickHouse client wrapper calls these to build statements and rows.
"""

import json
import os
import re

_TYPE_MAP = {
    "string": "String",
    "number": "Float64",
    "boolean": "Bool",
    "date": "DateTime64(3)",
}

# Platform columns every event table carries, whatever fields its type defines. They
# come from the top level of the event (cdc-service stamps them), not from `data`.
# The defaults fill rows written before the columns existed, all of which are tenant 1.
PLATFORM_COLUMNS: tuple[tuple[str, str], ...] = (
    ("tenant_id", "UInt16 DEFAULT 1"),
    ("company_code", "LowCardinality(String) DEFAULT ''"),
)
# An event that predates the stamp (still in the stream after an upgrade).
DEFAULT_TENANT_ID = int(os.getenv("TENANT_ID", "1"))

RESERVED: set[str] = {"event_id", "timestamp", "source", "data", "ingested_at",
                      *(name for name, _ in PLATFORM_COLUMNS)}

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    """Canonical identifier from a human-readable name: lowercase, runs of
    non-alphanumerics collapsed to '_', leading/trailing '_' trimmed."""
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def ch_type(field_type: str) -> str:
    """Map a config field type to a ClickHouse type. Unknown types -> String."""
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
    """ALTERs that add the platform columns an older table is missing, after `source`."""
    out, after = [], "source"
    for name, typ in PLATFORM_COLUMNS:
        if name not in existing:
            out.append(f"ALTER TABLE {database}.{table} ADD COLUMN IF NOT EXISTS {name} {typ} AFTER {after}")
        after = name
    return out


def _coerce(value, field_type: str):
    if value is None:
        return None
    try:
        if field_type == "number":
            return float(value)
        if field_type == "boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                return value.strip().lower() in {"true", "1", "yes", "t"}
            if isinstance(value, (int, float)):
                return bool(value)
            return None
        # string and date pass through as-is (ClickHouse parses ISO date strings,
        # matching how the existing events table ingests timestamps)
        if field_type == "date":
            return value
        return str(value)
    except (TypeError, ValueError):
        return None


def event_to_row(event: dict, fields: list[dict]) -> tuple[list[str], list]:
    columns = ["event_id", "timestamp", "source", "tenant_id", "company_code"]
    tenant = event.get("tenant_id")
    row = [event.get("event_id"), event.get("timestamp"), event.get("source"),
           int(tenant) if tenant is not None else DEFAULT_TENANT_ID,
           str(event.get("company_code") or "").strip()]
    raw_data = event.get("data")
    data = raw_data if isinstance(raw_data, dict) else {}
    for f in fields:
        if slug(f["name"]) in RESERVED:
            continue
        columns.append(slug(f["name"]))
        row.append(_coerce(data.get(f["name"]), f["type"]))
    columns.append("data")
    row.append(json.dumps(event))
    return columns, row


def field_columns(fields: list[dict]) -> list[tuple[str, str]]:
    """(slugged_name, ch_type) for each non-reserved field, in order."""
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
    # Two tenants can share an entity key (each has its own DB2), so the tenant leads.
    order = ", ".join(["tenant_id"] + [slug(k) for k in entity_key])
    return (
        f"CREATE TABLE IF NOT EXISTS {database}.{table} (\n    {cols_sql}\n)\n"
        f"ENGINE = ReplacingMergeTree(version)\n"
        f"ORDER BY ({order})\n"
        # entity-key columns are Nullable (mirroring the raw table); allow them in
        # the sorting key (ClickHouse rejects nullable ORDER BY columns by default)
        f"SETTINGS allow_nullable_key = 1"
    )


def build_current_mv_sql(database: str, event_type: str, fields: list[dict],
                         version_field: str | None) -> str:
    mv = current_mv_name(event_type)
    target = current_table_name(event_type)
    raw = raw_table_name(event_type)
    names = ", ".join(["tenant_id", "company_code"] + [name for name, _ in field_columns(fields)])
    version = _version_expr(version_field, "now()")
    # When version_field is a regular field it intentionally appears twice in the
    # SELECT: once as its own field column and once as `... AS version`, matching
    # the _current table's separate field column and version column.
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
    # When version_field is a regular field it intentionally appears twice in the
    # SELECT: once as its own field column and once as `... AS version`, matching
    # the _current table's separate field column and version column.
    return (
        f"INSERT INTO {database}.{target}\n"
        f"SELECT {names}, {version} AS version\n"
        f"FROM {database}.{raw}"
    )
