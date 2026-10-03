from datetime import datetime

import pytest

from app.metrics.sql import (
    MetricSqlError, build_grouped_sql, build_latest_bucket_sql, build_series_sql,
    build_total_sql, slug, value_expr,
)
from app.metrics.window import parse_bucket

V = "ct_reporting.kv_shipped_qty"
S, E = datetime(2026, 10, 2, 11), datetime(2026, 10, 3, 11)


def test_slug():
    assert slug("Perform a Pick") == "perform_a_pick"
    assert slug("Pick Qty") == "pick_qty"


@pytest.mark.parametrize("acc_type,expr", [
    ("COUNT", "sum(n)"), ("SUM", "sum(total)"), ("AVG", "if(sum(n) = 0, NULL, sum(total) / sum(n))"),
    ("MIN", "min(lo)"), ("MAX", "max(hi)"), ("DISTINCT", "uniqExact(distinct_key)"),
    ("LAST", "argMax(last_value, last_at)"),
])
def test_value_expressions_reaggregate_the_stored_parts(acc_type, expr):
    assert value_expr(acc_type) == expr


def test_unknown_type():
    with pytest.raises(MetricSqlError):
        value_expr("MEDIAN")


def test_total():
    sql, params = build_total_sql(V, "SUM", S, E)
    assert sql.startswith("SELECT sum(total) AS v FROM ct_reporting.kv_shipped_qty WHERE "
                          "bucket >= {start:DateTime} AND bucket < {end:DateTime}")
    assert sql.endswith("SETTINGS use_query_cache = 1, query_cache_ttl = 30, query_cache_share_between_users = 1")
    assert params == {"start": S, "end": E}
    assert "SETTINGS" not in build_total_sql(V, "SUM", S, E, cache=False)[0]


def test_snapshot_takes_the_latest_date():
    sql, _ = build_total_sql(V, "SUM", S, E, is_snapshot=True)
    assert "AND bucket_date = (SELECT max(bucket_date) FROM ct_reporting.kv_shipped_qty WHERE" in sql
    series, _ = build_series_sql(V, "SUM", parse_bucket("1d"), S, E, is_snapshot=True)
    assert "argMax(v, bd)" in series and "GROUP BY b, bd" in series


def test_grouped():
    sql, _ = build_grouped_sql(V, "COUNT", "warehouse_code", S, E)
    assert "SELECT warehouse_code AS g, sum(n) AS v" in sql and "GROUP BY g\nORDER BY v DESC" in sql
    with pytest.raises(MetricSqlError):
        build_grouped_sql(V, "COUNT", "x; DROP", S, E)


@pytest.mark.parametrize("bucket,expr,step", [
    ("1h", "toStartOfInterval(bucket, INTERVAL 3600 SECOND)", "STEP 3600"),
    ("1w", "toDateTime(toStartOfWeek(bucket, 1))", "STEP INTERVAL 1 WEEK"),
    ("1M", "toDateTime(toStartOfMonth(bucket))", "STEP INTERVAL 1 MONTH"),
])
def test_series_buckets(bucket, expr, step):
    sql, params = build_series_sql(V, "COUNT", parse_bucket(bucket), S, E)
    assert f"SELECT {expr} AS b" in sql and "ORDER BY b WITH FILL" in sql and step in sql
    assert "TO {end:DateTime}" in sql and params == {"start": S, "end": E}


def test_view_name_is_checked():
    with pytest.raises(MetricSqlError):
        build_total_sql("ct_events.perform_a_pick_raw", "SUM", S, E)
    with pytest.raises(MetricSqlError):
        build_total_sql("ct_reporting.kv_x; DROP TABLE y", "SUM", S, E)


def test_latest_bucket():
    sql, params = build_latest_bucket_sql(V, E)
    assert sql.startswith("SELECT max(bucket) FROM ct_reporting.kv_shipped_qty WHERE bucket < {end:DateTime}")
    assert params == {"end": E}
