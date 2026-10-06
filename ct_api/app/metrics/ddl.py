"""Generate the ClickHouse SQL for a measure: its SELECT, the kv_ view, and the
pre-aggregation table and refreshable materialized view behind it.

Pure string building, no I/O. Text reaches the SQL only as slugged or validated
identifiers ([A-Za-z0-9_]), the compiled filter from predicate.py (slugged
identifiers, numbers, quoted strings), a validated zone name, and integers.

Shape of every measure SELECT (two levels, on purpose):

    SELECT _b AS bucket, toDate(_b) AS bucket_date, _k0 AS <breakdown>, ...,
           [warehouse_key,] <value columns over _v / _t>
    FROM (
        SELECT <bucket expr> AS _b, <col> AS _k0, ..., <value col> AS _v, <time> AS _t
        FROM <source> [FINAL]
        WHERE <time guard> [AND (<filter>)]
        [UNION ALL <next event type> ...]
    )
    GROUP BY bucket, bucket_date, <breakdowns>[, warehouse_key][, distinct_key]

The inner level renames every source column to an underscore name that no source
uses, so a breakdown alias such as `whse AS warehouse_code` can never shadow a real
column the filter refers to (ClickHouse resolves aliases before columns in WHERE).
The conformed names only appear on the outer level, which has no WHERE.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

from app.metrics.definition import (
    NUMERIC_TYPES, RESERVED_COLUMNS, WAREHOUSE_PARTS, Breakdown, normalise_breakdowns,
)
from app.metrics.predicate import compile_filter
from app.metrics.sql import slug
from app.metrics.tz import ZoneError, validate_zone

REPORTING_DB = os.getenv("CT_REPORTING_DB", "ct_reporting")
EVENTS_DB = os.getenv("CLICKHOUSE_DATABASE", "ct_events")
METRIC_DB = os.getenv("CT_METRIC_DB", "ct_metric")

_TRUNC = {"1m": "toStartOfMinute", "15m": "toStartOfFifteenMinutes",
          "1h": "toStartOfHour", "1d": "toStartOfDay"}
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DECIMAL_RE = re.compile(r"^Decimal(?:32|64|128|256)?\((?:(\d+),\s*)?(\d+)\)$")


class MeasureDdlError(ValueError):
    """The measure cannot be turned into SQL: an unknown column, a bad type, a bad zone."""


@dataclass(frozen=True)
class MeasureSpec:
    id: str
    type: str
    source_kind: str                              # 'event' | 'view'
    event_sources: tuple[tuple[str, str], ...]    # (table, field column), both slugged; event only
    source_view: str | None
    value_column: str | None
    time_column: str
    detail_level: str
    is_snapshot: bool
    filter_sql: str
    breakdowns: tuple[Breakdown, ...]
    tz: str
    tenant_id: int = 1
    preaggregate: bool = False
    refresh_minutes: int = 2
    reporting_db: str = REPORTING_DB
    events_db: str = EVENTS_DB
    metric_db: str = METRIC_DB


def spec_from_accumulator(acc, *, tz: str, tenant_id: int = 1, preaggregate: bool = False,
                          refresh_minutes: int = 2) -> MeasureSpec:
    try:
        validate_zone(tz)
    except ZoneError as e:
        raise MeasureDdlError(str(e)) from e
    is_event = acc.source_kind == "event"
    sources = tuple((f"{slug(s['event_type'])}_raw", slug(s.get("field") or ""))
                    for s in (acc.event_sources or [])) if is_event else ()
    return MeasureSpec(
        id=acc.id, type=acc.type, source_kind=acc.source_kind, event_sources=sources,
        source_view=None if is_event else acc.source_view,
        value_column=None if is_event else acc.value_column,
        time_column="timestamp" if is_event else acc.time_column,
        detail_level=acc.detail_level, is_snapshot=bool(acc.is_snapshot),
        filter_sql=compile_filter(acc.filter or ""),
        breakdowns=tuple(normalise_breakdowns(acc.group_by, slug_fields=is_event)),
        tz=tz, tenant_id=int(tenant_id), preaggregate=preaggregate,
        refresh_minutes=int(refresh_minutes),
    )


# ------------------------------------------------------------------------- types

def _unwrap(ch_type: str) -> str:
    """Inner type without Nullable(...) / LowCardinality(...) wrappers."""
    t = ch_type.strip()
    while True:
        m = re.match(r"^(?:Nullable|LowCardinality)\((.*)\)$", t)
        if not m:
            return t
        t = m.group(1).strip()


def is_date(ch_type: str) -> bool:
    return _unwrap(ch_type) in ("Date", "Date32")


def is_temporal(ch_type: str) -> bool:
    t = _unwrap(ch_type)
    return t in ("Date", "Date32") or t.startswith("DateTime")


def is_numeric(ch_type: str) -> bool:
    t = _unwrap(ch_type)
    return bool(re.match(r"^(U?Int\d+|Float\d+|Decimal)", t)) or t == "Bool"


def pbi_safe(expr: str, ch_type: str) -> str:
    """Cast what Power BI cannot load: UInt64 and wide integers to Int64, decimals to
    Int64 (scale 0) or Float64. Casts propagate NULL, so nullability is kept."""
    t = _unwrap(ch_type)
    if t in ("UInt64", "Int128", "UInt128", "Int256", "UInt256"):
        return f"toInt64({expr})"
    m = _DECIMAL_RE.match(t)
    if m:
        return f"toInt64({expr})" if int(m.group(2)) == 0 else f"toFloat64({expr})"
    return expr


# ------------------------------------------------------------------------- pieces

def local_wallclock(expr: str, tz: str) -> str:
    """A UTC instant as tenant-local wall-clock, as a plain (zone-less) DateTime (A1)."""
    return f"toDateTime({expr} + toIntervalSecond(timeZoneOffset(toTimeZone({expr}, '{tz}'))))"


def effective_detail_level(spec: MeasureSpec, time_type: str) -> str:
    return "1d" if spec.source_kind == "view" and is_date(time_type) else spec.detail_level


def _time_value(spec: MeasureSpec, time_type: str) -> str:
    """The time column as a non-null local DateTime (used for LAST's last_at)."""
    col = spec.time_column
    if spec.source_kind == "event":
        return local_wallclock(col, spec.tz)
    base = f"assumeNotNull({col})" if time_type.startswith("Nullable(") else col
    return f"toDateTime({base})" if is_date(time_type) else base


def bucket_expr(spec: MeasureSpec, time_type: str) -> str:
    level = effective_detail_level(spec, time_type)
    if spec.source_kind == "view" and is_date(time_type):
        return _time_value(spec, time_type)
    return f"{_TRUNC[level]}({_time_value(spec, time_type)})"


# Placeholder values, not real times. CSnx empty dates import as the epoch; DB2 sentinel
# dates (9999-12-31) are clamped to the top of the ClickHouse range on load, so they
# arrive as 2149-06-06 (Date) or 2106-02-07 06:28:15 (DateTime). Left in, they put a
# measure's rows on 1 Jan 1970 or in 2106 and stretch every date axis. Checked against
# dv_task.completed_ts on 2026-10-03: 5 epoch-day rows and 4 clamped rows.
_DATE_GUARD = ("toDate('1970-01-01')", "toDate('2149-06-06')")
_DATETIME_GUARD = ("toDateTime('1970-01-02 00:00:00')", "toDateTime('2106-02-07 06:28:15')")


def time_where(spec: MeasureSpec, time_type: str) -> str:
    col = spec.time_column
    parts = [f"{col} IS NOT NULL"]
    if spec.source_kind == "view":
        lo, hi = _DATE_GUARD if is_date(time_type) else _DATETIME_GUARD
        parts.append(f"{col} > {lo} AND {col} < {hi}")
    if spec.filter_sql:
        parts.append(f"({spec.filter_sql})")
    return " AND ".join(parts)


def _has_warehouse_key(spec: MeasureSpec) -> bool:
    names = {b.as_ for b in spec.breakdowns}
    return all(p in names for p in WAREHOUSE_PARTS)


def _check(spec: MeasureSpec, sources: list[tuple[str, dict[str, str]]]) -> None:
    for name in [spec.time_column, spec.value_column or "", *(b.field for b in spec.breakdowns)]:
        if name and not _IDENT_RE.match(name):
            raise MeasureDdlError(f"{name!r} is not a column name")
    for b in spec.breakdowns:
        if b.as_ in RESERVED_COLUMNS:
            raise MeasureDdlError(f"breakdown name {b.as_!r} is reserved")
    for table, cols in sources:
        if spec.time_column not in cols:
            raise MeasureDdlError(f"{table} has no column {spec.time_column!r}")
        if not is_temporal(cols[spec.time_column]):
            raise MeasureDdlError(f"{table}.{spec.time_column} is {cols[spec.time_column]}, not a date or time")
        for b in spec.breakdowns:
            if b.field not in cols:
                raise MeasureDdlError(f"{table} has no column {b.field!r} (breakdown {b.as_!r})")


def _sources(spec: MeasureSpec, columns: dict[str, dict[str, str]]) -> list[tuple[str, str, str, dict[str, str]]]:
    """[(qualified table, FINAL or '', value column, its columns)] for each source."""
    if spec.source_kind == "event":
        if not spec.event_sources:
            raise MeasureDdlError("measure has no event sources")
        out = []
        for table, field in spec.event_sources:
            if table not in columns:
                raise MeasureDdlError(f"{spec.events_db}.{table} does not exist")
            out.append((f"{spec.events_db}.{table}", " FINAL", field, columns[table]))
        return out
    if not spec.source_view or spec.source_view not in columns:
        raise MeasureDdlError(f"{spec.reporting_db}.{spec.source_view} does not exist")
    return [(f"{spec.reporting_db}.{spec.source_view}", "", spec.value_column or "",
             columns[spec.source_view])]


# ------------------------------------------------------------------------- SELECT

def build_select(spec: MeasureSpec, columns: dict[str, dict[str, str]]) -> str:
    """`columns` maps each source (view name, or <type>_raw table) to {column: type}."""
    srcs = _sources(spec, columns)
    _check(spec, [(t, c) for t, _, _, c in srcs])
    needs_value = spec.type != "COUNT"
    needs_time = spec.type == "LAST"

    branches = []
    for table, final, value_col, cols in srcs:
        time_type = cols[spec.time_column]
        sel = [f"{bucket_expr(spec, time_type)} AS _b"]
        sel += [f"{pbi_safe(b.field, cols[b.field])} AS _k{i}" for i, b in enumerate(spec.breakdowns)]
        if needs_value:
            if not value_col or value_col not in cols:
                raise MeasureDdlError(f"{table} has no column {value_col!r}")
            vtype = cols[value_col]
            if spec.type in NUMERIC_TYPES and not is_numeric(vtype):
                raise MeasureDdlError(
                    f"{table}.{value_col} is {vtype}; {spec.type} needs a numeric column")
            v = pbi_safe(value_col, vtype) if spec.type == "DISTINCT" else value_col
            sel.append(f"{v} AS _v")
        if needs_time:
            sel.append(f"{_time_value(spec, time_type)} AS _t")
        branches.append(
            "SELECT " + ", ".join(sel) + f"\n        FROM {table}{final}\n"
            f"        WHERE {time_where(spec, time_type)}")
    inner = "\n        UNION ALL\n        ".join(branches)

    outer = ["_b AS bucket", "toDate(_b) AS bucket_date"]
    outer += [f"_k{i} AS {b.as_}" for i, b in enumerate(spec.breakdowns)]
    group = ["bucket", "bucket_date"] + [b.as_ for b in spec.breakdowns]
    if _has_warehouse_key(spec):
        idx = {b.as_: i for i, b in enumerate(spec.breakdowns)}
        c, f, w = (idx[p] for p in WAREHOUSE_PARTS)
        outer.append(f"concat(toString(_k{c}), '|', toString(_k{f}), '|', toString(_k{w})) AS warehouse_key")
        group.append("warehouse_key")
    outer += _value_columns(spec.type)
    if spec.type == "DISTINCT":
        group.append("distinct_key")

    return ("SELECT\n    " + ",\n    ".join(outer) +
            f"\nFROM (\n        {inner}\n)\nGROUP BY " + ", ".join(group))


def _value_columns(acc_type: str) -> list[str]:
    if acc_type == "COUNT":
        return ["toInt64(count()) AS n"]
    if acc_type in ("SUM", "AVG"):
        return ["toFloat64(sum(_v)) AS total", "toInt64(count(_v)) AS n"]   # n = rows with a value (A4)
    if acc_type == "MIN":
        return ["toFloat64(min(_v)) AS lo"]
    if acc_type == "MAX":
        return ["toFloat64(max(_v)) AS hi"]
    if acc_type == "DISTINCT":
        return ["_v AS distinct_key", "toInt64(count()) AS n"]
    if acc_type == "LAST":
        return ["toFloat64(argMax(_v, _t)) AS last_value", "max(_t) AS last_at"]
    raise MeasureDdlError(f"unsupported measure type: {acc_type}")


# ------------------------------------------------------------------------- DDL

def view_name(spec: MeasureSpec) -> str:
    return f"{spec.reporting_db}.kv_{spec.id}"


def agg_table(spec: MeasureSpec) -> str:
    return f"{spec.metric_db}.agg_{spec.id}"


def agg_mv(spec: MeasureSpec) -> str:
    return f"{spec.metric_db}.agg_{spec.id}_mv"


def build_probe_sql(spec: MeasureSpec, columns) -> str:
    """Checks the SELECT and returns its column names and types, without reading data."""
    return f"DESCRIBE (\n{build_select(spec, columns)}\n)"


def build_preview_sql(spec: MeasureSpec, columns, limit: int = 20) -> str:
    return f"SELECT * FROM (\n{build_select(spec, columns)}\n)\nORDER BY bucket DESC\nLIMIT {int(limit)}"


def build_view_ddl(spec: MeasureSpec, columns) -> str:
    return (f"CREATE OR REPLACE VIEW {view_name(spec)}\n"
            f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n{build_select(spec, columns)}")


def build_drop_ddl(spec: MeasureSpec) -> list[str]:
    return [f"DROP VIEW IF EXISTS {view_name(spec)}", *build_drop_preagg_ddl(spec)]


def build_drop_preagg_ddl(spec: MeasureSpec) -> list[str]:
    return [f"DROP VIEW IF EXISTS {agg_mv(spec)}", f"DROP TABLE IF EXISTS {agg_table(spec)}"]


def refresh_jitter(refresh_minutes: int) -> str:
    return "30 SECOND" if refresh_minutes <= 15 else "5 MINUTE"


def build_preagg_ddl(spec: MeasureSpec, columns, out_cols: list[tuple[str, str]]) -> list[str]:
    """Table, refreshable MV and the kv_ view over the table. `out_cols` is the
    (name, type) list from build_probe_sql, so the table matches the SELECT exactly.
    Column lists are written out everywhere: a `*` would silently mis-map columns
    if the order ever drifted (R7)."""
    names = [n for n, _ in out_cols]
    for n in names:
        if not _IDENT_RE.match(n):
            raise MeasureDdlError(f"unexpected column name {n!r} from the probe")
    typed = ", ".join(f"{n} {t}" for n, t in out_cols)
    cols = ", ".join(names)
    order = ", ".join(["tenant_id", "bucket"] + [b.as_ for b in spec.breakdowns])
    tenant = f"toUInt16({int(spec.tenant_id)})"
    return [
        f"CREATE TABLE IF NOT EXISTS {agg_table(spec)}\n"
        f"(tenant_id UInt16, {typed})\n"
        f"ENGINE = MergeTree ORDER BY ({order})\n"
        f"SETTINGS allow_nullable_key = 1",

        f"CREATE MATERIALIZED VIEW IF NOT EXISTS {agg_mv(spec)}\n"
        f"REFRESH EVERY {int(spec.refresh_minutes)} MINUTE RANDOMIZE FOR {refresh_jitter(spec.refresh_minutes)}"
        f" SETTINGS refresh_retries = 3\n"
        f"TO {agg_table(spec)} (tenant_id UInt16, {typed})\n"
        # The explicit alias matters: the builder appends COMMENT 'ddl:<hash>', and
        # ClickHouse 26.6 (Cloud) reads a bare COMMENT after a subquery as its alias.
        f"AS SELECT {tenant} AS tenant_id, {cols}\nFROM (\n{build_select(spec, columns)}\n) AS measure",

        f"CREATE OR REPLACE VIEW {view_name(spec)}\n"
        f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n"
        f"SELECT {cols}\nFROM {agg_table(spec)}\nWHERE tenant_id = {tenant}",
    ]
