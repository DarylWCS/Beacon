"""Generate the ClickHouse SQL for a measure: its SELECT, the kv_ view, and the
pre-aggregation table and refreshable materialized view behind it.

Pure string building, no I/O. Text reaches the SQL only as slugged or validated
identifiers ([A-Za-z0-9_]), the compiled filter from predicate.py (slugged
identifiers, numbers, quoted strings), a validated zone name, and integers.

Shape of every measure SELECT (two levels, on purpose):

    SELECT _tn AS tenant_id, _co AS company_code, _b AS bucket, toDate(_b) AS bucket_date,
           _k0 AS <breakdown>, ..., [warehouse_key,] <value columns over _v / _t>
    FROM (
        SELECT toUInt16(tenant_id) AS _tn, <company> AS _co, <bucket expr> AS _b,
               <col> AS _k0, ..., <value col> AS _v, <time> AS _t
        FROM <source> [FINAL]
        WHERE <time guard> [AND tenant_id IN (...)] [AND (<filter>)]
        [UNION ALL <next event type> ...]
    )
    GROUP BY tenant_id, company_code, bucket, bucket_date, <breakdowns>[, warehouse_key][, distinct_key]

tenant_id and company_code are carried from every source row, never stamped, so one view
holds every tenant (tenancy spec D3/D4). <company> is company_code, else cpy_cd, else ''.
Event timestamps are shifted by the UTC offset of the row's own tenant (tenant_wallclock).

The inner level renames every source column to an underscore name that no source
uses, so a breakdown alias such as `whse AS warehouse_code` can never shadow a real
column the filter refers to (ClickHouse resolves aliases before columns in WHERE).
The conformed names only appear on the outer level, which has no WHERE.

A pre-aggregated measure's kv_ view reads its agg_ table column for column, with one
exception: bucket_date is computed as toDate(bucket), not read from the stored column,
so that a reader's filter on it reaches the table's sorting key (build_preagg_ddl).

Where several pre-aggregated measures read one ct_reporting view, that view can be
materialised once into ct_metric.src_<view> and the measures read the table instead,
ordered behind it by DEPENDS ON (build_source_ddl; app/metrics/sources.py decides which
views). The measure SELECT is otherwise identical: only the name it reads from changes.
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
    tz: str                                       # the deployment tenant's zone: "now" in preview/reconcile
    # (tenant_id, UTC offset in seconds) for every enabled tenant. Event timestamps are UTC
    # and each row is shifted by its own tenant's offset; rows of other tenants are left out.
    tenant_offsets: tuple[tuple[int, int], ...] = ((1, 0),)
    preaggregate: bool = False
    refresh_minutes: int = 2
    # Read the measure's source view from its shared ct_metric.src_<view> table instead of
    # ct_reporting, and wait for that table's refresh (app/metrics/sources.py).
    read_from_source_table: bool = False
    reporting_db: str = REPORTING_DB
    events_db: str = EVENTS_DB
    metric_db: str = METRIC_DB


def zone_offset_seconds(tz: str) -> int:
    """A zone's UTC offset. Constant, because zones with daylight saving are refused (D7);
    a change in a zone's offset years ago is not followed."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return int(datetime.now(ZoneInfo(tz)).utcoffset().total_seconds())


def spec_from_accumulator(acc, *, tz: str, tenant_zones: dict[int, str] | None = None,
                          preaggregate: bool = False, refresh_minutes: int = 2,
                          read_from_source_table: bool = False) -> MeasureSpec:
    """`tenant_zones` is {tenant_id: zone} for every enabled tenant; by default tenant 1 in
    `tz`. Event measures bucket each row in its own tenant's zone."""
    zones = tenant_zones if tenant_zones else {1: tz}
    try:
        for zone in {tz, *zones.values()}:
            validate_zone(zone)
    except ZoneError as e:
        raise MeasureDdlError(str(e)) from e
    offsets = tuple(sorted((int(t), zone_offset_seconds(z)) for t, z in zones.items()))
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
        tz=tz, tenant_offsets=offsets, preaggregate=preaggregate,
        refresh_minutes=int(refresh_minutes),
        # Only a view-sourced measure has a view to materialise.
        read_from_source_table=bool(read_from_source_table) and not is_event,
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


def tenant_wallclock(expr: str, spec: MeasureSpec) -> str:
    """A UTC instant as wall-clock in the zone of the row's tenant. ClickHouse needs a
    constant zone in toTimeZone, so each tenant's (constant) offset is looked up instead."""
    ids = ", ".join(str(t) for t, _ in spec.tenant_offsets)
    secs = ", ".join(str(o) for _, o in spec.tenant_offsets)
    offset = (f"transform(toUInt16(tenant_id), CAST([{ids}] AS Array(UInt16)), "
              f"CAST([{secs}] AS Array(Int32)), toInt32(0))")
    return f"toDateTime({expr} + toIntervalSecond({offset}))"


def effective_detail_level(spec: MeasureSpec, time_type: str) -> str:
    return "1d" if spec.source_kind == "view" and is_date(time_type) else spec.detail_level


def _time_value(spec: MeasureSpec, time_type: str) -> str:
    """The time column as a non-null local DateTime (used for LAST's last_at)."""
    col = spec.time_column
    if spec.source_kind == "event":
        return tenant_wallclock(col, spec)
    base = f"assumeNotNull({col})" if time_type.startswith("Nullable(") else col
    return f"toDateTime({base})" if is_date(time_type) else base


def bucket_expr(spec: MeasureSpec, time_type: str) -> str:
    level = effective_detail_level(spec, time_type)
    if spec.source_kind == "view" and is_date(time_type):
        return _time_value(spec, time_type)
    return f"{_TRUNC[level]}({_time_value(spec, time_type)})"


# Placeholder values, not real times. CSnx writes 1980-01-01 for "no date", and unset
# dates import as the epoch; DB2 sentinel dates (9999-12-31) are clamped to the top of
# the ClickHouse range on load, so they arrive as 2149-06-06 (Date) or 2106-02-07
# 06:28:15 (DateTime). Left in, they put a measure's rows in 1970, 1980 or 2106 and
# stretch every date axis. The low guard takes out the whole of 1 Jan 1980. Checked on
# Cloud on 2026-10-28: 15,767 dv_assignment.completed_ts rows, 237,025
# dv_assignment_line.ship_date rows and 66,528 dv_receipt_line.header_received_date
# rows were on 1980-01-01.
_DATE_GUARD = ("toDate('1980-01-01')", "toDate('2149-06-06')")
_DATETIME_GUARD = ("toDateTime('1980-01-01 23:59:59')", "toDateTime('2106-02-07 06:28:15')")


def time_where(spec: MeasureSpec, time_type: str) -> str:
    col = spec.time_column
    parts = [f"{col} IS NOT NULL"]
    if spec.source_kind == "event":
        # Only tenants with a known zone: a row of an unknown or disabled tenant would
        # otherwise be bucketed in UTC.
        parts.append(f"tenant_id IN ({', '.join(str(t) for t, _ in spec.tenant_offsets)})")
    if spec.source_kind == "view":
        lo, hi = _DATE_GUARD if is_date(time_type) else _DATETIME_GUARD
        parts.append(f"{col} > {lo} AND {col} < {hi}")
    if spec.filter_sql:
        parts.append(f"({spec.filter_sql})")
    return " AND ".join(parts)


def _has_warehouse_key(spec: MeasureSpec) -> bool:
    names = {b.as_ for b in spec.breakdowns}
    return all(p in names for p in WAREHOUSE_PARTS)


def group_columns(breakdowns, acc_type: str) -> list[str]:
    """The kv_ view's GROUP BY: one row per these columns. ct-odata takes its entity key
    from here (less bucket_date, which bucket determines), so the two cannot drift."""
    names = [b.as_ for b in breakdowns]
    group = ["tenant_id", "company_code", "bucket", "bucket_date", *names]
    if all(p in names for p in WAREHOUSE_PARTS):
        group.append("warehouse_key")
    if acc_type == "DISTINCT":
        group.append("distinct_key")
    return group


def _check(spec: MeasureSpec, sources: list[tuple[str, dict[str, str]]]) -> None:
    for name in [spec.time_column, spec.value_column or "", *(b.field for b in spec.breakdowns)]:
        if name and not _IDENT_RE.match(name):
            raise MeasureDdlError(f"{name!r} is not a column name")
    for b in spec.breakdowns:
        if b.as_ in RESERVED_COLUMNS:
            raise MeasureDdlError(f"breakdown name {b.as_!r} is reserved")
    for table, cols in sources:
        if "tenant_id" not in cols:
            raise MeasureDdlError(f"{table} has no column 'tenant_id'; every measure source must carry it")
        if spec.time_column not in cols:
            raise MeasureDdlError(f"{table} has no column {spec.time_column!r}")
        if not is_temporal(cols[spec.time_column]):
            raise MeasureDdlError(f"{table}.{spec.time_column} is {cols[spec.time_column]}, not a date or time")
        for b in spec.breakdowns:
            if b.field not in cols:
                raise MeasureDdlError(f"{table} has no column {b.field!r} (breakdown {b.as_!r})")


def company_expr(cols: dict[str, str]) -> str:
    """The source's company as a non-null String: company_code (dv_ views, event tables),
    else cpy_cd (rv_ views), else '' for a source with no company."""
    for name in ("company_code", "cpy_cd"):
        if name in cols:
            return f"ifNull(toString({name}), '')"
    return "''"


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
    # The shared source table is the view materialised column for column, so its columns
    # are the view's: only the name the SELECT reads from changes (sources.py).
    table = (source_table_name(spec.source_view, spec.metric_db) if spec.read_from_source_table
             else f"{spec.reporting_db}.{spec.source_view}")
    return [(table, "", spec.value_column or "", columns[spec.source_view])]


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
        sel = ["toUInt16(tenant_id) AS _tn", f"{company_expr(cols)} AS _co",
               f"{bucket_expr(spec, time_type)} AS _b"]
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

    outer = ["_tn AS tenant_id", "_co AS company_code", "_b AS bucket", "toDate(_b) AS bucket_date"]
    outer += [f"_k{i} AS {b.as_}" for i, b in enumerate(spec.breakdowns)]
    if _has_warehouse_key(spec):
        idx = {b.as_: i for i, b in enumerate(spec.breakdowns)}
        f, w = (idx[p] for p in WAREHOUSE_PARTS)
        outer.append(f"concat(_co, '|', toString(_k{f}), '|', toString(_k{w})) AS warehouse_key")
    outer += _value_columns(spec.type)
    group = group_columns(spec.breakdowns, spec.type)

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


# ------------------------------------------------------- shared source tables

def _checked_view(view: str) -> str:
    if not _IDENT_RE.match(view or ""):
        raise MeasureDdlError(f"unexpected source view name {view!r}")
    return view


def source_table_name(view: str, metric_db: str = METRIC_DB) -> str:
    """The view materialised. The view keeps its own prefix (src_dv_..., src_rv_...), so
    a dv_x and an rv_x can never land on the same table."""
    return f"{metric_db}.src_{_checked_view(view)}"


def source_mv_name(view: str, metric_db: str = METRIC_DB) -> str:
    return f"{metric_db}.src_{_checked_view(view)}_mv"


def build_source_ddl(view: str, out_cols: list[tuple[str, str]], *, refresh_minutes: int,
                     time_column: str | None = None, reporting_db: str = REPORTING_DB,
                     metric_db: str = METRIC_DB) -> list[str]:
    """Table and refreshable view that materialise one ct_reporting view.

    `out_cols` is the (name, type) list from DESCRIBE, so the table matches the view
    exactly. Columns are written out rather than `*` for the same reason the measure
    tables write them out (R7): a `*` would silently mis-map if the view's column order
    drifted. Not APPEND, so each refresh atomically replaces the table and a reader never
    sees a partial one.
    """
    names = [n for n, _ in out_cols]
    for n in names:
        if not _IDENT_RE.match(n):
            raise MeasureDdlError(f"unexpected column name {n!r} from the probe")
    if not names:
        raise MeasureDdlError(f"{reporting_db}.{view} returned no columns")
    if "tenant_id" not in names:
        raise MeasureDdlError(f"{reporting_db}.{view} has no tenant_id, so it cannot be shared")
    typed = ", ".join(f"{n} {t}" for n, t in out_cols)
    cols = ", ".join(names)
    # tenant_id first, as everywhere else: one table holds every tenant and readers are
    # limited to theirs by the row policy the builder adds. The time column joins the key
    # only when every consumer shares it, and only if the view really has it.
    key = ["tenant_id"] + [c for c in ("company_code", time_column) if c and c in names]
    return [
        f"CREATE TABLE IF NOT EXISTS {source_table_name(view, metric_db)}\n"
        f"({typed})\n"
        f"ENGINE = MergeTree ORDER BY ({', '.join(key)})\n"
        f"SETTINGS allow_nullable_key = 1",

        f"CREATE MATERIALIZED VIEW IF NOT EXISTS {source_mv_name(view, metric_db)}\n"
        f"REFRESH EVERY {int(refresh_minutes)} MINUTE"
        f" RANDOMIZE FOR {refresh_jitter(int(refresh_minutes))}"
        f" SETTINGS refresh_retries = 3\n"
        f"TO {source_table_name(view, metric_db)} ({typed})\n"
        f"AS SELECT {cols}\nFROM {reporting_db}.{_checked_view(view)}",
    ]


def build_drop_source_ddl(view: str, metric_db: str = METRIC_DB) -> list[str]:
    """Drop the refreshable view before the table it writes to."""
    return [f"DROP VIEW IF EXISTS {source_mv_name(view, metric_db)}",
            f"DROP TABLE IF EXISTS {source_table_name(view, metric_db)}"]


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


# ------------------------------------------------------------------------- tenant scope

# Users that read every tenant: ClickHouse's own background work (refreshable views and
# dictionary loads run with currentUser() = '', checked on Cloud 2026-10-11; no account
# can log in with an empty name); ct-api (`default`), which binds the reader's tenant in
# its own queries; the measure builder; the assistant; and the Cloud SQL console
# (administrators). Everyone else reading through a ct_reporting view sees only the
# tenant ct_admin.tenant_of_user maps them to, and nothing if unmapped.
TENANT_SERVICE_USERS = ("", "default", "ct_metric_builder", "ct_ai")
TENANT_POLICY_NAME = "tenant_scope"
# The policy applies TO the definers of the ct_reporting views, not TO the readers: a
# policy is matched against a SQL SECURITY DEFINER view's definer, while currentUser()
# inside it is the reader (phase 0 spike, checks A and D). Users reading tables directly
# (backups, operators, the console) are not subject to it.
TENANT_POLICY_SUBJECTS = ("default", "ct_metric_builder")
# Tables whose tenant_id 0 rows belong to every tenant, so the policy lets them through.
# ct_plan.metric_thresholds keeps a metric's default thresholds under tenant_id 0 and its
# company overrides under the owning tenant (kv__thresholds); the standard rule would hide
# the defaults from every reader. The variant lives here, not in an argument, because every
# caller builds the DDL from a table list it discovers from ClickHouse
# (app/schema/generators/tenant_scope.py, bootstrap.py, snapshot.py, reporting step 70)
# and none of them could know to ask for it.
TENANT_POLICY_PUBLIC_ROW_TABLES = ("ct_plan.metric_thresholds",)
_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$")


def tenant_policy_predicate(public_rows: bool = False) -> str:
    service = ", ".join(f"'{u}'" for u in TENANT_SERVICE_USERS)
    return (f"currentUser() IN ({service}) OR startsWith(currentUser(), 'sql-console') "
            + ("OR tenant_id = 0 " if public_rows else "")
            + f"OR tenant_id = dictGetOrDefault('ct_admin.tenant_of_user', 'tenant_id', "
              f"currentUser(), toUInt16(0))")


def build_tenant_policy_ddl(table: str) -> str:
    """The row policy that limits readers of `table` (db.table) to their own tenant."""
    if not _TABLE_RE.match(table):
        raise MeasureDdlError(f"not a table name: {table!r}")
    predicate = tenant_policy_predicate(table in TENANT_POLICY_PUBLIC_ROW_TABLES)
    return (f"CREATE ROW POLICY OR REPLACE {TENANT_POLICY_NAME} ON {table} "
            f"FOR SELECT USING {predicate} "
            f"AS PERMISSIVE TO {', '.join(TENANT_POLICY_SUBJECTS)}")


def build_drop_preagg_ddl(spec: MeasureSpec) -> list[str]:
    return [f"DROP VIEW IF EXISTS {agg_mv(spec)}", f"DROP TABLE IF EXISTS {agg_table(spec)}"]


def refresh_jitter(refresh_minutes: int) -> str:
    return "30 SECOND" if refresh_minutes <= 15 else "5 MINUTE"


def _preagg_schedule_tail(spec: MeasureSpec) -> str:
    """What follows REFRESH EVERY n MINUTE: either jitter, or a dependency on the shared
    source's refreshable view, which must name the view and not the table it writes to.

    A dependent gets no RANDOMIZE FOR. ClickHouse's grammar allows both, but does not say
    whether randomization still applies once a view has a dependency (spec R1), and the
    dependency already spreads the work: a dependent starts only when its source finishes.
    """
    if spec.read_from_source_table and spec.source_view:
        return f" DEPENDS ON {source_mv_name(spec.source_view, spec.metric_db)}"
    return f" RANDOMIZE FOR {refresh_jitter(spec.refresh_minutes)}"


def build_preagg_ddl(spec: MeasureSpec, columns, out_cols: list[tuple[str, str]]) -> list[str]:
    """Table, refreshable MV and the kv_ view over the table. `out_cols` is the
    (name, type) list from build_probe_sql, so the table matches the SELECT exactly.
    Column lists are written out everywhere: a `*` would silently mis-map columns
    if the order ever drifted (R7). The table stores bucket_date; the view works it
    out from bucket instead, so a filter on it reaches the sorting key."""
    names = [n for n, _ in out_cols]
    for n in names:
        if not _IDENT_RE.match(n):
            raise MeasureDdlError(f"unexpected column name {n!r} from the probe")
    if "bucket_date" in names and "bucket" not in names:
        raise MeasureDdlError("the probe returned bucket_date without bucket")
    typed = ", ".join(f"{n} {t}" for n, t in out_cols)
    cols = ", ".join(names)
    # The view computes bucket_date rather than reading the stored column: bucket is the
    # third part of the table's ORDER BY and toDate is monotonic, so ClickHouse turns a
    # condition on bucket_date into a range on bucket and uses the primary key. The stored
    # column is in no index, so filtering on it reads the table in full. Same name, same
    # place, same type (both are toDate of the bucket expression), same value on every row.
    view_cols = ", ".join("toDate(bucket) AS bucket_date" if n == "bucket_date" else n
                          for n in names)
    # tenant_id and company_code come from the SELECT (its first two columns), so one
    # table holds every tenant; readers are limited to theirs outside the view (D5).
    order = ", ".join(["tenant_id", "company_code", "bucket"] + [b.as_ for b in spec.breakdowns])
    return [
        f"CREATE TABLE IF NOT EXISTS {agg_table(spec)}\n"
        f"({typed})\n"
        f"ENGINE = MergeTree ORDER BY ({order})\n"
        f"SETTINGS allow_nullable_key = 1",

        f"CREATE MATERIALIZED VIEW IF NOT EXISTS {agg_mv(spec)}\n"
        f"REFRESH EVERY {int(spec.refresh_minutes)} MINUTE{_preagg_schedule_tail(spec)}"
        f" SETTINGS refresh_retries = 3\n"
        f"TO {agg_table(spec)} ({typed})\n"
        # The explicit alias matters: the builder appends COMMENT 'ddl:<hash>', and
        # ClickHouse 26.6 (Cloud) reads a bare COMMENT after a subquery as its alias.
        f"AS SELECT {cols}\nFROM (\n{build_select(spec, columns)}\n) AS measure",

        f"CREATE OR REPLACE VIEW {view_name(spec)}\n"
        f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n"
        f"SELECT {view_cols}\nFROM {agg_table(spec)}",
    ]
