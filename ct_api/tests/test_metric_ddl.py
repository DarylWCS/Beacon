from types import SimpleNamespace as NS

import pytest

from app.metrics import ddl
from app.metrics.ddl import MeasureDdlError, pbi_safe

TZ = "Africa/Johannesburg"
SHIP = {"dv_shipment_line": {
    "company_code": "String", "facility_code": "String", "warehouse_code": "String",
    "customer_code": "String", "order_number": "Int32", "shipped_qty": "Int32",
    "header_ship_date": "Date", "line_count": "UInt8", "big": "UInt64", "amount": "Decimal(15, 2)",
    "qty_dec": "Decimal(9, 0)",
}}
TASK = {"dv_task": {"warehouse_code": "String", "pallet_qty": "Int32",
                    "completed_ts": "Nullable(DateTime)", "task_type_code": "String"}}
PICK = {"perform_a_pick_raw": {"timestamp": "DateTime64(3)", "warehouse": "Nullable(String)",
                               "company": "Nullable(String)", "section": "Nullable(String)",
                               "pick_qty": "Nullable(Float64)"}}
MOVE = {"item_movement_raw": {"timestamp": "DateTime64(3)", "warehouse": "Nullable(String)",
                              "qty": "Nullable(Float64)"}}
WH = [{"field": "company_code"}, {"field": "facility_code"}, {"field": "warehouse_code"}]


def view(**kw):
    base = dict(id="shipped_qty", type="SUM", source_kind="view", event_sources=[],
                source_view="dv_shipment_line", value_column="shipped_qty",
                time_column="header_ship_date", detail_level="1h", is_snapshot=False,
                filter="", group_by=[])
    return NS(**{**base, **kw})


def event(**kw):
    base = dict(id="pick_qty", type="SUM", source_kind="event",
                event_sources=[{"event_type": "Perform a Pick", "field": "Pick Qty"}],
                source_view=None, value_column=None, time_column="timestamp",
                detail_level="1h", is_snapshot=False, filter="", group_by=[])
    return NS(**{**base, **kw})


def sel(acc, columns, **kw):
    return ddl.build_select(ddl.spec_from_accumulator(acc, tz=TZ, **kw), columns)


# ------------------------------------------------------------------ value columns

@pytest.mark.parametrize("acc_type,expected", [
    ("COUNT", ["toInt64(count()) AS n"]),
    ("SUM", ["toFloat64(sum(_v)) AS total", "toInt64(count(_v)) AS n"]),
    ("AVG", ["toFloat64(sum(_v)) AS total", "toInt64(count(_v)) AS n"]),
    ("MIN", ["toFloat64(min(_v)) AS lo"]),
    ("MAX", ["toFloat64(max(_v)) AS hi"]),
    ("DISTINCT", ["_v AS distinct_key", "toInt64(count()) AS n"]),
])
def test_value_columns_per_type(acc_type, expected):
    value = "order_number" if acc_type == "DISTINCT" else "shipped_qty"
    sql = sel(view(type=acc_type, value_column=None if acc_type == "COUNT" else value), SHIP)
    for piece in expected:
        assert piece in sql
    if acc_type == "COUNT":
        assert "_v" not in sql


def test_distinct_key_is_grouped():
    sql = sel(view(type="DISTINCT", value_column="order_number"), SHIP)
    assert sql.rstrip().endswith("distinct_key")
    assert "GROUP BY bucket, bucket_date" in sql


def test_last_uses_local_time():
    sql = sel(view(type="LAST", source_view="dv_task", value_column="pallet_qty",
                   time_column="completed_ts"), TASK)
    assert "toFloat64(argMax(_v, _t)) AS last_value" in sql
    assert "max(_t) AS last_at" in sql
    assert "assumeNotNull(completed_ts) AS _t" in sql


# ------------------------------------------------------------------ time handling

def test_date_column_forces_day_and_guards_placeholders():
    acc = view(detail_level="1h")
    sql = sel(acc, SHIP)
    assert "toDateTime(header_ship_date) AS _b" in sql
    assert "toStartOfHour" not in sql
    assert "header_ship_date > toDate('1970-01-01') AND header_ship_date < toDate('2149-06-06')" in sql
    spec = ddl.spec_from_accumulator(acc, tz=TZ)
    assert ddl.effective_detail_level(spec, "Date") == "1d"


def test_nullable_datetime_is_not_null_and_unwrapped():
    sql = sel(view(source_view="dv_task", value_column="pallet_qty", time_column="completed_ts",
                   detail_level="15m"), TASK)
    assert "toStartOfFifteenMinutes(assumeNotNull(completed_ts)) AS _b" in sql
    assert "completed_ts IS NOT NULL" in sql
    assert "completed_ts > toDateTime('1970-01-02 00:00:00')" in sql
    assert "completed_ts < toDateTime('2106-02-07 06:28:15')" in sql


def test_event_source_buckets_in_local_wallclock():
    sql = sel(event(), PICK)
    assert ("toStartOfHour(toDateTime(timestamp + toIntervalSecond("
            "timeZoneOffset(toTimeZone(timestamp, 'Africa/Johannesburg'))))) AS _b") in sql
    assert "FROM ct_events.perform_a_pick_raw FINAL" in sql
    assert "WHERE timestamp IS NOT NULL" in sql
    assert "1970" not in sql                       # placeholder guards are for replica views only


def test_event_one_minute_detail():
    assert "toStartOfMinute(" in sel(event(detail_level="1m"), PICK)


def test_bad_zone_is_refused():
    with pytest.raises(MeasureDdlError, match="daylight saving"):
        ddl.spec_from_accumulator(event(), tz="Europe/London")
    with pytest.raises(MeasureDdlError, match="unknown"):
        ddl.spec_from_accumulator(event(), tz="Mars/Base")


# ------------------------------------------------------------------ breakdowns

def test_breakdown_alias_only_on_outer_level():
    acc = event(group_by=[{"field": "Warehouse", "as": "warehouse_code"}, "Section"],
                filter="warehouse = '110'")
    sql = sel(acc, PICK)
    inner, outer = sql.split("FROM (", 1)[1], sql.split("FROM (", 1)[0]
    assert "warehouse AS _k0" in inner and "section AS _k1" in inner
    assert "_k0 AS warehouse_code" in outer and "_k1 AS section" in outer
    assert "(warehouse = '110')" in inner                  # filter sees the real column
    assert "GROUP BY bucket, bucket_date, warehouse_code, section" in sql


def test_warehouse_key_only_with_all_three_codes():
    with_all = sel(view(group_by=WH), SHIP)
    assert "AS warehouse_key" in with_all and "warehouse_key" in with_all.split("GROUP BY")[1]
    assert "AS warehouse_key" not in sel(view(group_by=WH[2:]), SHIP)


def test_unknown_breakdown_column():
    with pytest.raises(MeasureDdlError, match="no column 'nope'"):
        sel(view(group_by=[{"field": "nope"}]), SHIP)


# ------------------------------------------------------------------ sources and checks

def test_multi_event_sources_union():
    acc = event(event_sources=[{"event_type": "Perform a Pick", "field": "Pick Qty"},
                               {"event_type": "Item Movement", "field": "Qty"}],
                group_by=["Warehouse"], filter="warehouse = '1'")
    sql = sel(acc, {**PICK, **MOVE})
    assert "UNION ALL" in sql
    assert sql.count("FINAL") == 2
    assert sql.count("(warehouse = '1')") == 2
    assert "pick_qty AS _v" in sql and "qty AS _v" in sql


def test_missing_source():
    with pytest.raises(MeasureDdlError, match="does not exist"):
        sel(view(source_view="dv_nope"), SHIP)
    with pytest.raises(MeasureDdlError, match="does not exist"):
        sel(event(), {})


def test_sum_over_text_is_refused():
    with pytest.raises(MeasureDdlError, match="needs a numeric column"):
        sel(view(value_column="customer_code"), SHIP)


def test_time_column_must_be_temporal():
    with pytest.raises(MeasureDdlError, match="not a date or time"):
        sel(view(time_column="customer_code"), SHIP)


# ------------------------------------------------------------------ Power BI types

@pytest.mark.parametrize("ch_type,expected", [
    ("UInt64", "toInt64(x)"), ("Nullable(UInt64)", "toInt64(x)"),
    ("Decimal(9, 0)", "toInt64(x)"), ("Decimal(38, 1)", "toFloat64(x)"), ("Decimal64(2)", "toFloat64(x)"),
    ("UInt8", "x"), ("Int32", "x"), ("String", "x"), ("LowCardinality(Nullable(String))", "x"),
])
def test_pbi_safe(ch_type, expected):
    assert pbi_safe("x", ch_type) == expected


def test_breakdown_and_distinct_key_casts():
    sql = sel(view(type="DISTINCT", value_column="big", group_by=[{"field": "qty_dec"}]), SHIP)
    assert "toInt64(big) AS _v" in sql
    assert "toInt64(qty_dec) AS _k0" in sql


# ------------------------------------------------------------------ DDL statements

def test_view_ddl_and_drop():
    spec = ddl.spec_from_accumulator(view(), tz=TZ)
    assert ddl.build_view_ddl(spec, SHIP).startswith(
        "CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty\nDEFINER = CURRENT_USER SQL SECURITY DEFINER AS\nSELECT")
    assert ddl.build_drop_ddl(spec) == [
        "DROP VIEW IF EXISTS ct_reporting.kv_shipped_qty",
        "DROP VIEW IF EXISTS ct_metric.agg_shipped_qty_mv",
        "DROP TABLE IF EXISTS ct_metric.agg_shipped_qty",
    ]
    assert ddl.build_probe_sql(spec, SHIP).startswith("DESCRIBE (")


def test_preagg_ddl():
    spec = ddl.spec_from_accumulator(view(group_by=WH), tz=TZ, tenant_id=1, preaggregate=True,
                                     refresh_minutes=60)
    out = [("bucket", "DateTime"), ("bucket_date", "Date"), ("company_code", "String"),
           ("facility_code", "String"), ("warehouse_code", "String"), ("warehouse_key", "String"),
           ("total", "Float64"), ("n", "Int64")]
    table, mv, kv = ddl.build_preagg_ddl(spec, SHIP, out)
    assert "CREATE TABLE IF NOT EXISTS ct_metric.agg_shipped_qty" in table
    assert "ORDER BY (tenant_id, bucket, company_code, facility_code, warehouse_code)" in table
    assert "allow_nullable_key = 1" in table
    assert "REFRESH EVERY 60 MINUTE RANDOMIZE FOR 5 MINUTE SETTINGS refresh_retries = 3" in mv
    assert "TO ct_metric.agg_shipped_qty (tenant_id UInt16, bucket DateTime," in mv
    assert "AS SELECT toUInt16(1) AS tenant_id, bucket, bucket_date, company_code" in mv
    assert "*" not in mv.split("FROM (")[0]                  # explicit columns, never *
    assert mv.rstrip().endswith(") AS measure")                # so an appended COMMENT is not read as an alias
    assert kv.endswith("FROM ct_metric.agg_shipped_qty\nWHERE tenant_id = toUInt16(1)")
    assert "SELECT bucket, bucket_date, company_code" in kv


def test_refresh_jitter():
    assert ddl.refresh_jitter(2) == "30 SECOND"
    assert ddl.refresh_jitter(15) == "30 SECOND"
    assert ddl.refresh_jitter(60) == "5 MINUTE"
