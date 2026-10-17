"""SQL that GET /values runs against a measure's view, ct_reporting.kv_<id>.

Every kv_ view has the same shape (app/metrics/ddl.py): `bucket` (tenant-local
wall-clock, zone-less DateTime), `bucket_date`, the breakdown columns, and the stored
parts of its aggregate (total / n / lo / hi / distinct_key / last_value + last_at).
These queries only ever re-aggregate those parts, so a total over any window or any
breakdown is exact. Time bounds are bound parameters ({start:DateTime}); the only text
interpolated is a validated view name, a validated column name, and integers.

`filters` narrows any of these to rows whose breakdown columns hold given values, as
[(column, value), ...]. Values are bound as strings and compared with toString(column),
so a card can pin warehouse 01 whether the column is a String or a number.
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
# Every Beacon user reads through ct-api's one ClickHouse user, so the cache is shared
# without sharing entries between ClickHouse users. They must not be shared: a shared
# entry is served to any user who sends the same text, whatever their row policy, so a
# tenant's Power BI account could read ct-api's all-tenant result (tenancy phase 4).
QUERY_CACHE = "SETTINGS use_query_cache = 1, query_cache_ttl = 30, query_cache_share_between_users = 0"

_RANGE = "bucket >= {start:DateTime} AND bucket < {end:DateTime}"


Filters = list[tuple[str, str]]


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


def _column(column: str) -> str:
    if not _COLUMN_RE.match(column):
        raise MetricSqlError(f"not a column name: {column!r}")
    return column


def _filter_sql(filters: Filters | None, tenant: int) -> tuple[str, dict]:
    """The reader's tenant, then one equality per filter, and their parameters. Every kv_
    view holds every tenant (tenancy spec D4), so no query may leave the tenant out."""
    if not isinstance(tenant, int) or isinstance(tenant, bool) or tenant < 1:
        raise MetricSqlError(f"a measure query needs the reader's tenant, got {tenant!r}")
    sql, params = " AND tenant_id = {tenant:UInt16}", {"tenant": tenant}
    for i, (column, value) in enumerate(filters or []):
        sql += f" AND toString({_column(column)}) = {{f{i}:String}}"
        params[f"f{i}"] = str(value)
    return sql, params


def _where(filters: Filters | None, tenant: int) -> tuple[str, dict]:
    """The range predicate plus the tenant and the filters, and their parameters."""
    sql, params = _filter_sql(filters, tenant)
    return _RANGE + sql, params


def _cached(sql: str, cache: bool) -> str:
    return f"{sql}\n{QUERY_CACHE}" if cache else sql


def _snapshot_filter(view: str, where: str = _RANGE) -> str:
    """Snapshot measures (stock positions) take the latest date in the range, never a sum
    across dates: summing daily stock counts every pallet once per day."""
    return f" AND bucket_date = (SELECT max(bucket_date) FROM {view} WHERE {where})"


def build_total_sql(view: str, acc_type: str, start, end, *, is_snapshot: bool = False,
                    cache: bool = True, filters: Filters | None = None,
                    tenant: int) -> tuple[str, dict]:
    v = _view(view)
    where, fp = _where(filters, tenant)
    sql = f"SELECT {value_expr(acc_type)} AS v FROM {v} WHERE {where}"
    if is_snapshot:
        sql += _snapshot_filter(v, where)
    return _cached(sql, cache), {"start": start, "end": end, **fp}


def build_grouped_sql(view: str, acc_type: str, column: str, start, end, *,
                      is_snapshot: bool = False, cache: bool = True,
                      filters: Filters | None = None, tenant: int) -> tuple[str, dict]:
    v = _view(view)
    where, fp = _where(filters, tenant)
    sql = f"SELECT {_column(column)} AS g, {value_expr(acc_type)} AS v FROM {v} WHERE {where}"
    if is_snapshot:
        sql += _snapshot_filter(v, where)
    sql += "\nGROUP BY g\nORDER BY v DESC"
    return _cached(sql, cache), {"start": start, "end": end, **fp}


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
                     is_snapshot: bool = False, cache: bool = True,
                     filters: Filters | None = None, tenant: int) -> tuple[str, dict]:
    v = _view(view)
    b, fill_from, step = _series_bucket(bucket)
    value = value_expr(acc_type)
    where, fp = _where(filters, tenant)
    if is_snapshot:
        inner = (f"SELECT {b} AS b, bucket_date AS bd, {value} AS v FROM {v} WHERE {where} "
                 f"GROUP BY b, bd")
        head = f"SELECT b, argMax(v, bd) AS v, count() AS r FROM ({inner})\nGROUP BY b"
    else:
        # r: source rows in the bucket. WITH FILL gives a filled bucket r = 0, which is how
        # a card tells "no data" from a real zero (has_data; a heatmap hatches it).
        head = f"SELECT {b} AS b, {value} AS v, count() AS r\nFROM {v}\nWHERE {where}\nGROUP BY b"
    sql = (f"{head}\nORDER BY b WITH FILL\n"
           f"  FROM {fill_from}\n  TO {{end:DateTime}} STEP {step}")
    return _cached(sql, cache), {"start": start, "end": end, **fp}


def build_grouped_series_sql(view: str, acc_type: str, column: str, bucket: Bucket, start,
                             end, groups: list[str], *, is_snapshot: bool = False,
                             cache: bool = True, filters: Filters | None = None,
                             tenant: int) -> tuple[str, dict]:
    """One row per (group, bucket) that has data, for `groups` only. Not filled: the
    caller lines each group up on the bucket labels of the ungrouped series."""
    v = _view(view)
    col = _column(column)
    b, _, _ = _series_bucket(bucket)
    value = value_expr(acc_type)
    where, fp = _where(filters, tenant)
    where += f" AND toString({col}) IN {{groups:Array(String)}}"
    if is_snapshot:
        inner = (f"SELECT toString({col}) AS g, {b} AS b, bucket_date AS bd, {value} AS v "
                 f"FROM {v} WHERE {where} GROUP BY g, b, bd")
        sql = f"SELECT g, b, argMax(v, bd) AS v FROM ({inner})\nGROUP BY g, b"
    else:
        sql = (f"SELECT toString({col}) AS g, {b} AS b, {value} AS v\nFROM {v}\n"
               f"WHERE {where}\nGROUP BY g, b")
    return _cached(sql, cache), {"start": start, "end": end, "groups": list(groups), **fp}


def build_latest_bucket_sql(view: str, end, *, cache: bool = True,
                            filters: Filters | None = None, tenant: int) -> tuple[str, dict]:
    v = _view(view)
    fsql, fp = _filter_sql(filters, tenant)
    sql = f"SELECT max(bucket) FROM {v} WHERE bucket < {{end:DateTime}}{fsql}"
    return _cached(sql, cache), {"end": end, **fp}


def build_dimension_values_sql(view: str, column: str, since, *, limit: int = 1000,
                               cache: bool = True, tenant: int) -> tuple[str, dict]:
    """The distinct values of one breakdown column since `since`, for a filter picker."""
    v = _view(view)
    col = _column(column)
    tsql, tp = _filter_sql(None, tenant)
    sql = (f"SELECT DISTINCT toString({col}) AS g FROM {v} "
           f"WHERE bucket >= {{since:DateTime}}{tsql} AND {col} IS NOT NULL\n"
           f"ORDER BY g LIMIT {int(limit)}")
    return _cached(sql, cache), {"since": since, **tp}


def build_status_sql(ids: list[str], reporting_db: str) -> tuple[str, dict]:
    """Freshness for the measures behind one metric (kv__status, plan Task 5). Not cached."""
    return (f"SELECT measure_id, mode, last_success_time, age_seconds, is_stale "
            f"FROM {reporting_db}.kv__status WHERE has({{ids:Array(String)}}, measure_id)",
            {"ids": ids})
