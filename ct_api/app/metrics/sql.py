"""Compile an accumulator definition into ClickHouse SQL over <slug>_raw tables.

Pure string building. Time predicates use clickhouse-connect server-side bindings
({start:DateTime64(3)} / {end:DateTime64(3)}); all other interpolated values are
slugged identifiers ([a-z0-9_]) or validated integers, so they are injection-safe.
"""

import re
from datetime import datetime

_SLUG_RE = re.compile(r"[^a-z0-9]+")

# COUNT is handled specially (no value column). The rest aggregate over `val`.
_VALUE_AGG = {
    "SUM": "sum(val)",
    "AVG": "avg(val)",
    "MIN": "min(val)",
    "MAX": "max(val)",
    "LAST": "argMax(val, timestamp)",
    "DISTINCT": "uniqExact(val)",
}


class MetricSqlError(ValueError):
    """Raised for an unsupported accumulator type or empty sources."""


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def _agg_expr(acc_type: str) -> str:
    if acc_type == "COUNT":
        return "count()"
    if acc_type in _VALUE_AGG:
        return _VALUE_AGG[acc_type]
    raise MetricSqlError(f"unsupported accumulator type: {acc_type}")


def _where(filter_sql: str) -> str:
    """Time window plus the measure's compiled row filter (see metrics/predicate.py)."""
    where = "WHERE timestamp >= {start:DateTime64(3)} AND timestamp < {end:DateTime64(3)}"
    if filter_sql:
        where += f" AND ({filter_sql})"
    return where


def _union(acc_type: str, event_sources: list[dict], database: str, filter_sql: str = "") -> str:
    if not event_sources:
        raise MetricSqlError("accumulator has no event_sources")
    where = _where(filter_sql)
    parts = []
    for src in event_sources:
        table = f"{slug(database)}.{slug(src['event_type'])}_raw"
        if acc_type == "COUNT":
            select = "SELECT timestamp"
        else:
            select = f"SELECT {slug(src['field'])} AS val, timestamp"
        parts.append(f"{select} FROM {table} FINAL {where}")
    return "\n    UNION ALL\n    ".join(parts)


def build_total_sql(acc_type: str, event_sources: list[dict], database: str,
                    start: datetime, end: datetime, filter_sql: str = "") -> tuple[str, dict]:
    agg = _agg_expr(acc_type)
    inner = _union(acc_type, event_sources, database, filter_sql)
    sql = f"SELECT {agg} AS v FROM (\n    {inner}\n)"
    return sql, {"start": start, "end": end}


def build_series_sql(acc_type: str, event_sources: list[dict], database: str,
                     start: datetime, end: datetime, bucket_seconds: int,
                     filter_sql: str = "") -> tuple[str, dict]:
    agg = _agg_expr(acc_type)
    inner = _union(acc_type, event_sources, database, filter_sql)
    n = int(bucket_seconds)
    sql = (
        f"SELECT toStartOfInterval(timestamp, INTERVAL {n} SECOND) AS bucket, {agg} AS v\n"
        f"FROM (\n    {inner}\n)\n"
        f"GROUP BY bucket\n"
        f"ORDER BY bucket WITH FILL\n"
        f"  FROM toStartOfInterval({{start:DateTime64(3)}}, INTERVAL {n} SECOND)\n"
        f"  TO toStartOfInterval({{end:DateTime64(3)}}, INTERVAL {n} SECOND) STEP {n}"
    )
    return sql, {"start": start, "end": end}


def _grouped_union(acc_type: str, event_sources: list[dict], database: str, group_by: str,
                   filter_sql: str = "") -> str:
    if not event_sources:
        raise MetricSqlError("accumulator has no event_sources")
    g = slug(group_by)
    where = _where(filter_sql)
    parts = []
    for src in event_sources:
        table = f"{slug(database)}.{slug(src['event_type'])}_raw"
        if acc_type == "COUNT":
            select = f"SELECT {g} AS g, timestamp"
        else:
            select = f"SELECT {slug(src['field'])} AS val, {g} AS g, timestamp"
        parts.append(f"{select} FROM {table} FINAL {where}")
    return "\n    UNION ALL\n    ".join(parts)


def build_grouped_sql(acc_type: str, event_sources: list[dict], database: str,
                      start: datetime, end: datetime, group_by: str,
                      filter_sql: str = "") -> tuple[str, dict]:
    agg = _agg_expr(acc_type)
    inner = _grouped_union(acc_type, event_sources, database, group_by, filter_sql)
    sql = (
        f"SELECT g, {agg} AS v FROM (\n    {inner}\n)\n"
        f"GROUP BY g\n"
        f"ORDER BY v DESC"
    )
    return sql, {"start": start, "end": end}
