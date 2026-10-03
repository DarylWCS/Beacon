"""SQL that GET /values runs against a measure's view, ct_reporting.kv_<id>.

Every kv_ view has the same shape (app/metrics/ddl.py): `bucket` (tenant-local
wall-clock, zone-less DateTime), `bucket_date`, the breakdown columns, and the stored
parts of its aggregate (total / n / lo / hi / distinct_key / last_value + last_at).
These queries only ever re-aggregate those parts, so a total over any window or any
breakdown is exact. Time bounds are bound parameters ({start:DateTime}); the only text
interpolated is a validated view name, a validated column name, and integers.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:            # window.py imports definition.py, which imports slug from here
    from app.metrics.window import Bucket

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_VIEW_RE = re.compile(r"^[a-z_][a-z0-9_]*\.kv_[a-z][a-z0-9_]*$")
_COLUMN_RE = re.compile(r"^[a-z][a-z0-9_]*$")

# Re-aggregating the stored parts (plan Task 7).
VALUE = {
    "COUNT": "sum(n)",
    "SUM": "sum(total)",
    "AVG": "if(sum(n) = 0, NULL, sum(total) / sum(n))",
    "MIN": "min(lo)",
    "MAX": "max(hi)",
    "DISTINCT": "uniqExact(distinct_key)",
    "LAST": "argMax(last_value, last_at)",
}

# Many people open the same board; the same card query then runs once per person per
# refresh. Bounds change at most once a minute (window.py), so 30 s of caching is safe.
QUERY_CACHE = "SETTINGS use_query_cache = 1, query_cache_ttl = 30, query_cache_share_between_users = 1"

_RANGE = "bucket >= {start:DateTime} AND bucket < {end:DateTime}"


class MetricSqlError(ValueError):
    """Raised for an unsupported measure type or an unsafe name."""


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def value_expr(acc_type: str) -> str:
    try:
        return VALUE[acc_type]
    except KeyError:
        raise MetricSqlError(f"unsupported measure type: {acc_type}") from None


def _view(view: str) -> str:
    if not _VIEW_RE.match(view):
        raise MetricSqlError(f"not a measure view: {view!r}")
    return view


def _cached(sql: str, cache: bool) -> str:
    return f"{sql}\n{QUERY_CACHE}" if cache else sql


def _snapshot_filter(view: str) -> str:
    """Snapshot measures (stock positions) take the latest date in the range, never a sum
    across dates: summing daily stock counts every pallet once per day."""
    return f" AND bucket_date = (SELECT max(bucket_date) FROM {view} WHERE {_RANGE})"


def build_total_sql(view: str, acc_type: str, start, end, *, is_snapshot: bool = False,
                    cache: bool = True) -> tuple[str, dict]:
    v = _view(view)
    sql = f"SELECT {value_expr(acc_type)} AS v FROM {v} WHERE {_RANGE}"
    if is_snapshot:
        sql += _snapshot_filter(v)
    return _cached(sql, cache), {"start": start, "end": end}


def build_grouped_sql(view: str, acc_type: str, column: str, start, end, *,
                      is_snapshot: bool = False, cache: bool = True) -> tuple[str, dict]:
    v = _view(view)
    if not _COLUMN_RE.match(column):
        raise MetricSqlError(f"not a column name: {column!r}")
    sql = f"SELECT {column} AS g, {value_expr(acc_type)} AS v FROM {v} WHERE {_RANGE}"
    if is_snapshot:
        sql += _snapshot_filter(v)
    sql += "\nGROUP BY g\nORDER BY v DESC"
    return _cached(sql, cache), {"start": start, "end": end}


def _series_bucket(bucket: Bucket) -> tuple[str, str, str]:
    """(bucket expression, WITH FILL FROM, STEP) for a series."""
    if bucket.kind == "week":
        return "toDateTime(toStartOfWeek(bucket, 1))", "{start:DateTime}", "INTERVAL 1 WEEK"
    if bucket.kind == "month":
        return "toDateTime(toStartOfMonth(bucket))", "{start:DateTime}", "INTERVAL 1 MONTH"
    n = int(bucket.seconds)
    return (f"toStartOfInterval(bucket, INTERVAL {n} SECOND)",
            f"toStartOfInterval({{start:DateTime}}, INTERVAL {n} SECOND)", str(n))


def build_series_sql(view: str, acc_type: str, bucket: Bucket, start, end, *,
                     is_snapshot: bool = False, cache: bool = True) -> tuple[str, dict]:
    v = _view(view)
    b, fill_from, step = _series_bucket(bucket)
    value = value_expr(acc_type)
    if is_snapshot:
        inner = (f"SELECT {b} AS b, bucket_date AS bd, {value} AS v FROM {v} WHERE {_RANGE} "
                 f"GROUP BY b, bd")
        head = f"SELECT b, argMax(v, bd) AS v FROM ({inner})\nGROUP BY b"
    else:
        head = f"SELECT {b} AS b, {value} AS v\nFROM {v}\nWHERE {_RANGE}\nGROUP BY b"
    sql = (f"{head}\nORDER BY b WITH FILL\n"
           f"  FROM {fill_from}\n  TO {{end:DateTime}} STEP {step}")
    return _cached(sql, cache), {"start": start, "end": end}


def build_latest_bucket_sql(view: str, end, *, cache: bool = True) -> tuple[str, dict]:
    v = _view(view)
    return _cached(f"SELECT max(bucket) FROM {v} WHERE bucket < {{end:DateTime}}", cache), {"end": end}


def build_status_sql(ids: list[str], reporting_db: str) -> tuple[str, dict]:
    """Freshness for the measures behind one metric (kv__status, plan Task 5). Not cached."""
    return (f"SELECT measure_id, mode, last_success_time, age_seconds, is_stale "
            f"FROM {reporting_db}.kv__status WHERE has({{ids:Array(String)}}, measure_id)",
            {"ids": ids})
