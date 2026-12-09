from types import SimpleNamespace as NS

import pytest

from app.metrics import ddl
from app.metrics.ddl import MeasureDdlError, pbi_safe

TZ = "Africa/Johannesburg"
SHIP = {"dv_shipment_line": {
    "tenant_id": "UInt16", "company_code": "String", "facility_code": "String", "warehouse_code": "String",
    "customer_code": "String", "order_number": "Int32", "shipped_qty": "Int32",
    "header_ship_date": "Date", "line_count": "UInt8", "big": "UInt64", "amount": "Decimal(15, 2)",
    "qty_dec": "Decimal(9, 0)",
}}
TASK = {"dv_task": {"tenant_id": "UInt16", "warehouse_code": "String", "pallet_qty": "Int32",
                    "completed_ts": "Nullable(DateTime)", "task_type_code": "String"}}
PICK = {"perform_a_pick_raw": {"tenant_id": "UInt16", "company_code": "LowCardinality(String)",
                               "timestamp": "DateTime64(3)", "warehouse": "Nullable(String)",
                               "company": "Nullable(String)", "section": "Nullable(String)",
                               "pick_qty": "Nullable(Float64)"}}
MOVE = {"item_movement_raw": {"tenant_id": "UInt16", "company_code": "LowCardinality(String)",
                              "timestamp": "DateTime64(3)", "warehouse": "Nullable(String)",
                              "qty": "Nullable(Float64)"}}
WH = [{"field": "company_code"}, {"field": "facility_code"}, {"field": "warehouse_code"}]
# The pre-aggregation table's columns, written out: test_preagg_ddl asserts the table and
# the MV byte for byte, because the builder hashes them to decide whether to refill.
PREAGG_TYPED = ("tenant_id UInt16, company_code String, bucket DateTime, bucket_date Date, "
                "facility_code String, warehouse_code String, warehouse_key String, "
                "total Float64, n Int64")
PREAGG_COLS = ("tenant_id, company_code, bucket, bucket_date, facility_code, warehouse_code, "
               "warehouse_key, total, n")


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
    assert "GROUP BY tenant_id, company_code, bucket, bucket_date" in sql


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
    assert "header_ship_date > toDate('1980-01-01') AND header_ship_date < toDate('2149-06-06')" in sql
    spec = ddl.spec_from_accumulator(acc, tz=TZ)
    assert ddl.effective_detail_level(spec, "Date") == "1d"


def test_nullable_datetime_is_not_null_and_unwrapped():
    sql = sel(view(source_view="dv_task", value_column="pallet_qty", time_column="completed_ts",
                   detail_level="15m"), TASK)
    assert "toStartOfFifteenMinutes(assumeNotNull(completed_ts)) AS _b" in sql
    assert "completed_ts IS NOT NULL" in sql
    assert "completed_ts > toDateTime('1980-01-01 23:59:59')" in sql
    assert "completed_ts < toDateTime('2106-02-07 06:28:15')" in sql


def test_event_source_buckets_in_local_wallclock():
    sql = sel(event(), PICK)
    assert ("toStartOfHour(toDateTime(timestamp + toIntervalSecond(transform(toUInt16(tenant_id), "
            "CAST([1] AS Array(UInt16)), CAST([7200] AS Array(Int32)), toInt32(0))))) AS _b") in sql
    assert "FROM ct_events.perform_a_pick_raw FINAL" in sql
    assert "WHERE timestamp IS NOT NULL AND tenant_id IN (1)" in sql
    assert "1980" not in sql                       # placeholder guards are for replica views only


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
    assert "GROUP BY tenant_id, company_code, bucket, bucket_date, warehouse_code, section" in sql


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
    spec = ddl.spec_from_accumulator(view(group_by=WH), tz=TZ, preaggregate=True,
                                     refresh_minutes=60)
    out = [("tenant_id", "UInt16"), ("company_code", "String"), ("bucket", "DateTime"),
           ("bucket_date", "Date"), ("facility_code", "String"), ("warehouse_code", "String"), ("warehouse_key", "String"),
           ("total", "Float64"), ("n", "Int64")]
    table, mv, kv = ddl.build_preagg_ddl(spec, SHIP, out)
    # The builder hashes the table and the MV to decide whether to refill (builder._deploy),
    # so these two are spelled out in full: an accidental byte here rebuilds every measure.
    assert table == (
        "CREATE TABLE IF NOT EXISTS ct_metric.agg_shipped_qty\n"
        f"({PREAGG_TYPED})\n"
        "ENGINE = MergeTree ORDER BY (tenant_id, company_code, bucket, facility_code, warehouse_code)\n"
        "SETTINGS allow_nullable_key = 1")
    assert mv.startswith(
        "CREATE MATERIALIZED VIEW IF NOT EXISTS ct_metric.agg_shipped_qty_mv\n"
        "REFRESH EVERY 60 MINUTE RANDOMIZE FOR 5 MINUTE SETTINGS refresh_retries = 3\n"
        f"TO ct_metric.agg_shipped_qty ({PREAGG_TYPED})\n"
        f"AS SELECT {PREAGG_COLS}\nFROM (\n")
    assert "toUInt16(1)" not in mv                           # carried from the source, never stamped
    assert "*" not in mv.split("FROM (")[0]                  # explicit columns, never *
    assert mv.rstrip().endswith(") AS measure")                # so an appended COMMENT is not read as an alias
    # The view computes bucket_date from bucket, so a filter on it uses the sorting key.
    # Same name, same fourth place, same Date type: Power BI and ct-odata see no change.
    assert kv == (
        "CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty\n"
        "DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n"
        "SELECT tenant_id, company_code, bucket, toDate(bucket) AS bucket_date, facility_code,"
        " warehouse_code, warehouse_key, total, n\n"
        "FROM ct_metric.agg_shipped_qty")                   # every tenant; readers are scoped outside
    assert "bucket, bucket_date," not in kv                  # never the stored column again
    assert "bucket_date Date" in table                       # which the table still stores


def test_preagg_ddl_needs_bucket_for_bucket_date():
    """The view rewrites bucket_date to toDate(bucket): a probe shape without bucket
    would silently drop the column, so it fails instead."""
    spec = ddl.spec_from_accumulator(view(), tz=TZ, preaggregate=True)
    out = [("tenant_id", "UInt16"), ("company_code", "String"), ("bucket_date", "Date"),
           ("total", "Float64"), ("n", "Int64")]
    with pytest.raises(MeasureDdlError, match="bucket_date without bucket"):
        ddl.build_preagg_ddl(spec, SHIP, out)


def test_refresh_jitter():
    assert ddl.refresh_jitter(2) == "30 SECOND"
    assert ddl.refresh_jitter(15) == "30 SECOND"
    assert ddl.refresh_jitter(60) == "5 MINUTE"


# ------------------------------------------------------------------ tenant and company

def test_every_source_carries_tenant_and_company():
    sql = sel(view(group_by=WH), SHIP)
    inner = sql.split("FROM (", 1)[1]
    assert "toUInt16(tenant_id) AS _tn" in inner
    assert "ifNull(toString(company_code), '') AS _co" in inner
    head = [line.strip() for line in sql.splitlines()[1:4]]
    assert head == ["_tn AS tenant_id,", "_co AS company_code,", "_b AS bucket,"]
    # warehouse_key keeps its company|facility|warehouse values, from the fixed company column
    assert "concat(_co, '|', toString(_k0), '|', toString(_k1)) AS warehouse_key" in sql


def test_company_code_breakdown_is_implied():
    sql = sel(view(group_by=WH), SHIP)
    assert sql.count("AS company_code") == 1                 # not repeated as a breakdown
    assert "_k2" not in sql


def test_rv_source_takes_cpy_cd_and_no_company_is_blank():
    rv = {"rv_scwt_task": {"tenant_id": "UInt16", "cpy_cd": "String", "qty": "Int32", "ts": "DateTime"}}
    acc = view(source_view="rv_scwt_task", value_column="qty", time_column="ts")
    assert "ifNull(toString(cpy_cd), '') AS _co" in sel(acc, rv)
    none = {"rv_x": {"tenant_id": "UInt16", "qty": "Int32", "ts": "DateTime"}}
    assert "'' AS _co" in sel(view(source_view="rv_x", value_column="qty", time_column="ts"), none)


def test_source_without_tenant_is_refused():
    no_tenant = {"dv_shipment_line": {k: v for k, v in SHIP["dv_shipment_line"].items() if k != "tenant_id"}}
    with pytest.raises(MeasureDdlError, match="tenant_id"):
        sel(view(), no_tenant)


def test_event_rows_shift_by_their_own_tenant():
    spec = ddl.spec_from_accumulator(event(), tz=TZ, tenant_zones={1: TZ, 2: "Asia/Kolkata", 3: "UTC"})
    sql = ddl.build_select(spec, PICK)
    assert "CAST([1, 2, 3] AS Array(UInt16)), CAST([7200, 19800, 0] AS Array(Int32))" in sql
    assert "tenant_id IN (1, 2, 3)" in sql
    with pytest.raises(MeasureDdlError, match="daylight saving"):
        ddl.spec_from_accumulator(event(), tz=TZ, tenant_zones={1: TZ, 2: "Europe/London"})


def test_view_sources_are_not_shifted_or_tenant_filtered():
    sql = sel(view(), SHIP)
    assert "transform(" not in sql and "tenant_id IN" not in sql


def test_tenant_policy_ddl():
    sql = ddl.build_tenant_policy_ddl("ct_metric.agg_shipped_qty")
    assert sql.startswith("CREATE ROW POLICY OR REPLACE tenant_scope ON ct_metric.agg_shipped_qty FOR SELECT USING ")
    assert "currentUser() IN ('', 'default', 'ct_metric_builder', 'ct_ai')" in sql   # '' = background work
    assert "startsWith(currentUser(), 'sql-console')" in sql
    assert "tenant_id = dictGetOrDefault('ct_admin.tenant_of_user', 'tenant_id', currentUser(), toUInt16(0))" in sql
    assert sql.endswith("AS PERMISSIVE TO default, ct_metric_builder")      # the view definers
    with pytest.raises(MeasureDdlError):
        ddl.build_tenant_policy_ddl("ct_metric.agg_x; DROP TABLE y")


# ------------------------------------------------------------------ shared source tables

SRC_OUT = [("tenant_id", "UInt16"), ("company_code", "String"),
           ("header_ship_date", "Date"), ("shipped_qty", "Int32")]
SRC_TYPED = "tenant_id UInt16, company_code String, header_ship_date Date, shipped_qty Int32"


def test_source_ddl():
    """Spelled out in full: the builder hashes these two to decide whether to rebuild the
    shared table, so a stray byte rebuilds it and every measure that waits on it."""
    table, mv = ddl.build_source_ddl("dv_shipment_line", SRC_OUT, refresh_minutes=30,
                                     time_column="header_ship_date")
    assert table == (
        "CREATE TABLE IF NOT EXISTS ct_metric.src_dv_shipment_line\n"
        f"({SRC_TYPED})\n"
        "ENGINE = MergeTree ORDER BY (tenant_id, company_code, header_ship_date)\n"
        "SETTINGS allow_nullable_key = 1")
    assert mv == (
        "CREATE MATERIALIZED VIEW IF NOT EXISTS ct_metric.src_dv_shipment_line_mv\n"
        "REFRESH EVERY 30 MINUTE RANDOMIZE FOR 5 MINUTE SETTINGS refresh_retries = 3\n"
        f"TO ct_metric.src_dv_shipment_line ({SRC_TYPED})\n"
        "AS SELECT tenant_id, company_code, header_ship_date, shipped_qty\n"
        "FROM ct_reporting.dv_shipment_line")
    assert "APPEND" not in mv                    # atomic replacement: no partial table
    assert "*" not in mv                         # explicit columns, never *


def test_source_sorting_key_leaves_out_a_time_column_not_every_consumer_shares():
    table, _ = ddl.build_source_ddl("dv_shipment_line", SRC_OUT, refresh_minutes=30,
                                    time_column=None)
    assert "ORDER BY (tenant_id, company_code)\n" in table
    # a column the view does not have is ignored rather than written into the key
    other, _ = ddl.build_source_ddl("dv_shipment_line", SRC_OUT, refresh_minutes=30,
                                    time_column="not_a_column")
    assert "ORDER BY (tenant_id, company_code)\n" in other


def test_source_needs_tenant_id():
    out = [("company_code", "String"), ("shipped_qty", "Int32")]
    with pytest.raises(MeasureDdlError, match="no tenant_id"):
        ddl.build_source_ddl("dv_shipment_line", out, refresh_minutes=30)


@pytest.mark.parametrize("bad", ["dv_a; DROP TABLE x", "dv a", "", "dv-a"])
def test_source_refuses_an_odd_view_name(bad):
    with pytest.raises(MeasureDdlError):
        ddl.source_table_name(bad)


def test_source_drop_order():
    assert ddl.build_drop_source_ddl("dv_shipment_line") == [
        "DROP VIEW IF EXISTS ct_metric.src_dv_shipment_line_mv",
        "DROP TABLE IF EXISTS ct_metric.src_dv_shipment_line"]


def _shared(**kw):
    return ddl.spec_from_accumulator(view(**kw), tz=TZ, preaggregate=True, refresh_minutes=30,
                                     read_from_source_table=True)


def test_a_shared_measure_reads_the_table_not_the_view():
    sql = ddl.build_select(_shared(), SHIP)
    assert "FROM ct_metric.src_dv_shipment_line\n" in sql
    assert "ct_reporting.dv_shipment_line" not in sql
    # only the name changes: the measure is otherwise the same SELECT
    plain = ddl.build_select(ddl.spec_from_accumulator(view(), tz=TZ, preaggregate=True,
                                                       refresh_minutes=30), SHIP)
    assert sql.replace("ct_metric.src_dv_shipment_line",
                       "ct_reporting.dv_shipment_line") == plain


def test_a_shared_measure_waits_for_its_source_and_is_not_randomized():
    _, mv, _ = ddl.build_preagg_ddl(_shared(), SHIP, [
        ("tenant_id", "UInt16"), ("company_code", "String"), ("bucket", "DateTime"),
        ("bucket_date", "Date"), ("total", "Float64"), ("n", "Int64")])
    assert mv.startswith(
        "CREATE MATERIALIZED VIEW IF NOT EXISTS ct_metric.agg_shipped_qty_mv\n"
        "REFRESH EVERY 30 MINUTE DEPENDS ON ct_metric.src_dv_shipment_line_mv"
        " SETTINGS refresh_retries = 3\n")
    # R1: the docs do not say whether randomization still applies to a dependent view
    assert "RANDOMIZE" not in mv.split("\nTO ")[0]
    # the dependency names the refreshable view, never the table it writes to
    assert "DEPENDS ON ct_metric.src_dv_shipment_line " not in mv


def test_an_event_measure_has_no_view_to_share():
    spec = ddl.spec_from_accumulator(event(), tz=TZ, preaggregate=True,
                                     read_from_source_table=True)
    assert spec.read_from_source_table is False
    _, mv, _ = ddl.build_preagg_ddl(spec, PICK, [
        ("tenant_id", "UInt16"), ("company_code", "String"), ("bucket", "DateTime"),
        ("bucket_date", "Date"), ("total", "Float64"), ("n", "Int64")])
    assert "DEPENDS ON" not in mv
    assert "RANDOMIZE FOR" in mv
