"""Pure helpers: field-type mapping, CREATE/ALTER SQL, and event->row mapping.

No I/O. The ClickHouse client wrapper calls these to build statements and rows.
"""

import json
import re

_TYPE_MAP = {
    "string": "String",
    "number": "Float64",
    "boolean": "Bool",
    "date": "DateTime64(3)",
}

RESERVED: set[str] = {"event_id", "timestamp", "source", "data", "ingested_at"}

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
    columns = ["event_id", "timestamp", "source"]
    row = [event.get("event_id"), event.get("timestamp"), event.get("source")]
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
