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
    sql, params = build_total_sql(V, "SUM", S, E, tenant=1)
    assert sql.startswith("SELECT sum(total) AS v FROM ct_reporting.kv_shipped_qty WHERE "
                          "bucket >= {start:DateTime} AND bucket < {end:DateTime}")
    assert sql.endswith("SETTINGS use_query_cache = 1, query_cache_ttl = 30, query_cache_share_between_users = 0")
    assert params == {"start": S, "end": E, "tenant": 1}
    assert "SETTINGS" not in build_total_sql(V, "SUM", S, E, cache=False, tenant=1)[0]


def test_snapshot_takes_the_latest_date():
    sql, _ = build_total_sql(V, "SUM", S, E, is_snapshot=True, tenant=1)
    assert "AND bucket_date = (SELECT max(bucket_date) FROM ct_reporting.kv_shipped_qty WHERE" in sql
    series, _ = build_series_sql(V, "SUM", parse_bucket("1d"), S, E, is_snapshot=True, tenant=1)
    assert "argMax(v, bd)" in series and "GROUP BY b, bd" in series


def test_grouped():
    sql, _ = build_grouped_sql(V, "COUNT", "warehouse_code", S, E, tenant=1)
    assert "SELECT warehouse_code AS g, sum(n) AS v" in sql and "GROUP BY g\nORDER BY v DESC" in sql
    with pytest.raises(MetricSqlError):
        build_grouped_sql(V, "COUNT", "x; DROP", S, E, tenant=1)


@pytest.mark.parametrize("bucket,expr,step", [
    ("1h", "toStartOfInterval(bucket, INTERVAL 3600 SECOND)", "STEP 3600"),
    ("1w", "toDateTime(toStartOfWeek(bucket, 1))", "STEP INTERVAL 1 WEEK"),
    ("1M", "toDateTime(toStartOfMonth(bucket))", "STEP INTERVAL 1 MONTH"),
])
def test_series_buckets(bucket, expr, step):
    sql, params = build_series_sql(V, "COUNT", parse_bucket(bucket), S, E, tenant=1)
    assert f"SELECT {expr} AS b" in sql and "ORDER BY b WITH FILL" in sql and step in sql
    assert "TO {end:DateTime}" in sql and params == {"start": S, "end": E, "tenant": 1}


def test_view_name_is_checked():
    with pytest.raises(MetricSqlError):
        build_total_sql("ct_events.perform_a_pick_raw", "SUM", S, E, tenant=1)
    with pytest.raises(MetricSqlError):
        build_total_sql("ct_reporting.kv_x; DROP TABLE y", "SUM", S, E, tenant=1)


def test_latest_bucket():
    sql, params = build_latest_bucket_sql(V, E, tenant=1)
    assert sql.startswith("SELECT max(bucket) FROM ct_reporting.kv_shipped_qty WHERE bucket < {end:DateTime}")
    assert params == {"end": E, "tenant": 1}


def test_filters_bind_each_value_as_a_string():
    sql, params = build_total_sql(V, "SUM", S, E, filters=[("warehouse_code", "01"), ("section_code", "03")], tenant=1)
    assert "toString(warehouse_code) = {f0:String}" in sql
    assert "toString(section_code) = {f1:String}" in sql
    assert params["f0"] == "01" and params["f1"] == "03"


def test_filters_reach_the_snapshot_subquery_and_series():
    sql, _ = build_total_sql(V, "SUM", S, E, is_snapshot=True, filters=[("warehouse_code", "01")], tenant=1)
    assert sql.count("toString(warehouse_code) = {f0:String}") == 2
    sql, params = build_series_sql(V, "SUM", parse_bucket("1h"), S, E, filters=[("warehouse_code", "01")], tenant=1)
    assert "toString(warehouse_code) = {f0:String}" in sql and params["f0"] == "01"
    sql, params = build_latest_bucket_sql(V, E, filters=[("warehouse_code", "01")], tenant=1)
    assert "toString(warehouse_code) = {f0:String}" in sql and params["f0"] == "01"


def test_filter_column_must_be_safe():
    with pytest.raises(MetricSqlError):
        build_total_sql(V, "SUM", S, E, filters=[("x; DROP TABLE y", "1")], tenant=1)


def test_grouped_series_sql():
    from app.metrics.sql import build_grouped_series_sql
    sql, params = build_grouped_series_sql(V, "SUM", "warehouse_code", parse_bucket("1h"), S, E,
                                           ["01", "02"], filters=[("section_code", "03")], tenant=1)
    assert "SELECT toString(warehouse_code) AS g, toStartOfInterval(bucket, INTERVAL 3600 SECOND) AS b" in sql
    assert "toString(warehouse_code) IN {groups:Array(String)}" in sql
    assert "GROUP BY g, b" in sql and "WITH FILL" not in sql
    assert params["groups"] == ["01", "02"] and params["f0"] == "03"


def test_dimension_values_sql():
    from app.metrics.sql import build_dimension_values_sql
    sql, params = build_dimension_values_sql(V, "warehouse_code", S, tenant=1)
    assert "SELECT DISTINCT toString(warehouse_code) AS g FROM ct_reporting.kv_shipped_qty" in sql
    assert params == {"since": S, "tenant": 1}


def test_every_query_is_limited_to_the_tenant():
    for sql, params in (build_total_sql(V, "SUM", S, E, tenant=7),
                        build_latest_bucket_sql(V, E, tenant=7),
                        build_series_sql(V, "SUM", parse_bucket("1d"), S, E, is_snapshot=True, tenant=7)):
        assert "tenant_id = {tenant:UInt16}" in sql and params["tenant"] == 7
    snap, _ = build_total_sql(V, "SUM", S, E, is_snapshot=True, tenant=7)
    assert snap.count("tenant_id = {tenant:UInt16}") == 2         # the snapshot subquery too


@pytest.mark.parametrize("bad", [None, 0, -1, True, "1"])
def test_a_query_without_a_tenant_is_refused(bad):
    with pytest.raises(MetricSqlError, match="tenant"):
        build_total_sql(V, "SUM", S, E, tenant=bad)
