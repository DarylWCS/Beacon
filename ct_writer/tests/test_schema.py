"""Tests for the pure schema/SQL/row-mapping helpers."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from schema import (
    ch_type, raw_table_name, build_create_table_sql,
    build_alter_add_column_sql, build_alter_platform_columns_sql, event_to_row, RESERVED, slug,
    current_table_name, current_mv_name, field_columns,
    build_create_current_table_sql, build_current_mv_sql, build_current_backfill_sql,
)

FIELDS = [
    {"name": "task_id", "type": "number"},
    {"name": "employee_code", "type": "string"},
    {"name": "is_done", "type": "boolean"},
    {"name": "complete_date", "type": "date"},
]


# ---------------------------------------------------------------------------
# slug()
# ---------------------------------------------------------------------------

def test_slug_simple_cases():
    assert slug("Shipment Line") == "shipment_line"
    assert slug("PR Arrived") == "pr_arrived"
    assert slug("Perform a Pick") == "perform_a_pick"
    assert slug("already_snake") == "already_snake"


def test_slug_empty_and_all_special():
    assert slug("") == ""
    assert slug("###") == ""


def test_slug_pick_qty():
    assert slug("Pick Qty") == "pick_qty"


# ---------------------------------------------------------------------------
# ch_type()
# ---------------------------------------------------------------------------

def test_ch_type_mapping():
    assert ch_type("string") == "String"
    assert ch_type("number") == "Float64"
    assert ch_type("boolean") == "Bool"
    assert ch_type("date") == "DateTime64(3)"
    assert ch_type("unknown_falls_back") == "String"


# ---------------------------------------------------------------------------
# raw_table_name() — now slugifies the event_type
# ---------------------------------------------------------------------------

def test_raw_table_name_plain():
    assert raw_table_name("task_completed") == "task_completed_raw"


def test_raw_table_name_human_readable():
    assert raw_table_name("Perform a Pick") == "perform_a_pick_raw"


def test_raw_table_name_shipment_line():
    assert raw_table_name("Shipment Line") == "shipment_line_raw"


# ---------------------------------------------------------------------------
# build_create_table_sql() — column names must be slugged
# ---------------------------------------------------------------------------

def test_create_table_sql_has_envelope_and_typed_columns():
    sql = build_create_table_sql("ct_events", "task_completed_raw", FIELDS)
    assert "CREATE TABLE IF NOT EXISTS ct_events.task_completed_raw" in sql
    assert "event_id String" in sql
    assert "timestamp DateTime64(3)" in sql
    assert "source LowCardinality(Nullable(String))" in sql
    assert "tenant_id UInt16 DEFAULT 1" in sql
    assert "company_code LowCardinality(String) DEFAULT ''" in sql
    assert "task_id Nullable(Float64)" in sql
    assert "employee_code Nullable(String)" in sql
    assert "is_done Nullable(Bool)" in sql
    assert "complete_date Nullable(DateTime64(3))" in sql
    assert "data String" in sql
    assert "ingested_at DateTime DEFAULT now()" in sql
    assert "ENGINE = ReplacingMergeTree(ingested_at)" in sql
    assert "PARTITION BY toYYYYMM(timestamp)" in sql
    assert "ORDER BY (event_id)" in sql


def test_create_table_sql_slugs_spaced_field_names():
    fields = [{"name": "Pick Qty", "type": "number"}]
    sql = build_create_table_sql("ct_events", "perform_a_pick_raw", fields)
    assert "pick_qty Nullable(Float64)" in sql
    # Original name must NOT appear as a column identifier
    assert '"Pick Qty"' not in sql
    assert "`Pick Qty`" not in sql


def test_create_table_sql_skips_reserved_slug():
    # Field named "Timestamp" slugs to "timestamp" which is RESERVED -> skip
    fields = [
        {"name": "Timestamp", "type": "date"},
        {"name": "qty", "type": "number"},
    ]
    sql = build_create_table_sql("ct_events", "some_raw", fields)
    # "timestamp" appears as the envelope column type, but NOT as a user column
    # The envelope line is "timestamp DateTime64(3)" — check qty is present
    assert "qty Nullable(Float64)" in sql
    # Ensure only one "timestamp" column (the envelope one, not a duplicate user col)
    lines = [l.strip() for l in sql.splitlines()]
    timestamp_col_lines = [l for l in lines if l.startswith("timestamp ")]
    assert len(timestamp_col_lines) == 1


# ---------------------------------------------------------------------------
# build_alter_add_column_sql() — must emit the slugged column name
# ---------------------------------------------------------------------------

def test_alter_add_column_sql_plain():
    sql = build_alter_add_column_sql("ct_events", "task_completed_raw", "new_field", "number")
    assert sql == ("ALTER TABLE ct_events.task_completed_raw "
                   "ADD COLUMN IF NOT EXISTS new_field Nullable(Float64)")


def test_alter_add_column_sql_slugs_name():
    sql = build_alter_add_column_sql("ct_events", "perform_a_pick_raw", "Pick Qty", "number")
    assert sql == ("ALTER TABLE ct_events.perform_a_pick_raw "
                   "ADD COLUMN IF NOT EXISTS pick_qty Nullable(Float64)")


# ---------------------------------------------------------------------------
# event_to_row() — column names slugged, values read by original key
# ---------------------------------------------------------------------------

def test_event_to_row_maps_present_fields():
    event = {
        "event_id": "e1",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"task_id": 42, "employee_code": "DJF", "is_done": True, "complete_date": "2026-04-11"},
    }
    cols, row = event_to_row(event, FIELDS)
    assert cols == ["event_id", "timestamp", "source", "tenant_id", "company_code",
                    "task_id", "employee_code", "is_done", "complete_date", "data"]
    assert row[0] == "e1"
    assert row[1] == "2026-04-11T13:24:55Z"
    assert row[2] == "csnx.scwt_task"
    assert row[3] == 1              # no stamp on this event: the default tenant
    assert row[4] == ""             # ... and no company
    assert row[5] == 42.0           # number coerced to float
    assert row[6] == "DJF"
    assert row[7] is True
    assert row[8] == "2026-04-11"
    assert json.loads(row[9]) == event   # data column = full event JSON


def test_event_to_row_spaced_field_slugged_column_but_reads_original_key():
    """Column name in output is slug; value is read from data by original key."""
    fields = [{"name": "Pick Qty", "type": "number"}]
    event = {
        "event_id": "e10",
        "timestamp": "2026-06-27T00:00:00Z",
        "source": "csnx.scwt_task",
        "data": {"Pick Qty": 5},
    }
    cols, row = event_to_row(event, fields)
    assert "pick_qty" in cols
    idx = cols.index("pick_qty")
    assert row[idx] == 5.0   # read from "Pick Qty", coerced to float


def test_event_to_row_reserved_slug_skipped():
    """A field whose slug is RESERVED (e.g. 'Timestamp' -> 'timestamp') is omitted."""
    fields = [
        {"name": "Timestamp", "type": "date"},
        {"name": "qty", "type": "number"},
    ]
    event = {
        "event_id": "e11",
        "timestamp": "2026-06-27T00:00:00Z",
        "source": None,
        "data": {"Timestamp": "2026-06-27", "qty": 3},
    }
    cols, row = event_to_row(event, fields)
    # "timestamp" slug is reserved -> not duplicated as user column
    assert cols.count("timestamp") == 1   # only the envelope column
    assert "qty" in cols
    qty_idx = cols.index("qty")
    assert row[qty_idx] == 3.0


def test_event_to_row_absent_and_uncoercible_fields_become_null():
    event = {"event_id": "e2", "timestamp": "2026-04-11T00:00:00Z", "source": None,
             "data": {"task_id": "not-a-number"}}
    cols, row = event_to_row(event, FIELDS)
    # task_id present but uncoercible -> None; others absent -> None
    assert row[5] is None   # task_id
    assert row[6] is None   # employee_code absent
    assert row[7] is None   # is_done absent
    assert row[8] is None   # complete_date absent


def test_reserved_columns():
    assert RESERVED == {"event_id", "timestamp", "source", "data", "ingested_at",
                        "tenant_id", "company_code"}


def test_uncoercible_boolean_becomes_none():
    """Test that uncoercible boolean values (e.g., lists, dicts) map to None."""
    event = {
        "event_id": "e3",
        "timestamp": "2026-04-11T00:00:00Z",
        "source": None,
        "data": {"is_done": []},  # uncoercible: empty list
    }
    cols, row = event_to_row(event, FIELDS)
    # is_done should be None since [] is not coercible to boolean
    assert row[cols.index("is_done")] is None


def test_non_dict_data_yields_null_fields_but_preserves_full_event():
    """Test that a non-dict data value doesn't coerce to {}, but the data column still round-trips the full event."""
    event = {
        "event_id": "e4",
        "timestamp": "2026-04-11T00:00:00Z",
        "source": None,
        "data": "oops",  # not a dict
    }
    cols, row = event_to_row(event, FIELDS)
    # All field columns should be None since data is not a dict
    for name in ("task_id", "employee_code", "is_done", "complete_date"):
        assert row[cols.index(name)] is None
    # The data column (last) should still round-trip the full event
    assert json.loads(row[-1]) == event


# ---------------------------------------------------------------------------
# Current-state table / MV / backfill builders
# ---------------------------------------------------------------------------

CUR_FIELDS = [
    {"name": "Company", "type": "string"},
    {"name": "Pick Qty", "type": "number"},
    {"name": "Maint Timestamp", "type": "date"},
]


def test_current_table_and_mv_names():
    assert current_table_name("Perform a Pick") == "perform_a_pick_current"
    assert current_mv_name("Perform a Pick") == "perform_a_pick_current_mv"


def test_field_columns_slugs_and_excludes_reserved():
    cols = field_columns([{"name": "Company", "type": "string"}, {"name": "Timestamp", "type": "date"}])
    # "Timestamp" slugs to reserved 'timestamp' -> excluded
    assert cols == [("company", "String")]


def test_build_create_current_table_sql():
    sql = build_create_current_table_sql("ct_events", "Perform a Pick", CUR_FIELDS, ["Company", "Pick Qty"])
    assert "CREATE TABLE IF NOT EXISTS ct_events.perform_a_pick_current" in sql
    assert "company Nullable(String)" in sql
    assert "pick_qty Nullable(Float64)" in sql
    assert "maint_timestamp Nullable(DateTime64(3))" in sql
    assert "version DateTime64(3)" in sql
    assert "ENGINE = ReplacingMergeTree(version)" in sql
    assert "tenant_id UInt16" in sql and "company_code LowCardinality(String)" in sql
    assert "ORDER BY (tenant_id, company, pick_qty)" in sql
    assert "SETTINGS allow_nullable_key = 1" in sql


def test_build_current_mv_sql_with_version_field():
    sql = build_current_mv_sql("ct_events", "Perform a Pick", CUR_FIELDS, "Maint Timestamp")
    assert "CREATE MATERIALIZED VIEW IF NOT EXISTS ct_events.perform_a_pick_current_mv" in sql
    assert "TO ct_events.perform_a_pick_current" in sql
    assert "FROM ct_events.perform_a_pick_raw" in sql
    assert "maint_timestamp AS version" in sql
    assert "company, pick_qty, maint_timestamp" in sql
    # When version_field is a regular field, it appears twice: as field column and as version
    assert "SELECT tenant_id, company_code, company, pick_qty, maint_timestamp, maint_timestamp AS version" in sql


def test_build_current_mv_sql_without_version_field_uses_now():
    sql = build_current_mv_sql("ct_events", "Perform a Pick", CUR_FIELDS, None)
    assert "now() AS version" in sql


def test_build_current_backfill_sql():
    with_field = build_current_backfill_sql("ct_events", "Perform a Pick", CUR_FIELDS, "Maint Timestamp")
    assert with_field.startswith("INSERT INTO ct_events.perform_a_pick_current")
    assert "maint_timestamp AS version" in with_field
    assert "FROM ct_events.perform_a_pick_raw" in with_field
    no_field = build_current_backfill_sql("ct_events", "Perform a Pick", CUR_FIELDS, None)
    assert "ingested_at AS version" in no_field


# ---------------------------------------------------------------------------
# Platform columns: tenant_id and company_code
# ---------------------------------------------------------------------------

def test_event_to_row_reads_the_stamp():
    event = {"event_id": "e5", "timestamp": "2026-10-11T00:00:00Z", "source": "csnx.scwt_task",
             "tenant_id": 3, "company_code": " 01 ", "data": {"task_id": 1}}
    cols, row = event_to_row(event, FIELDS)
    assert row[cols.index("tenant_id")] == 3
    assert row[cols.index("company_code")] == "01"


def test_a_field_named_company_code_is_not_duplicated():
    fields = [{"name": "company_code", "type": "string"}, {"name": "qty", "type": "number"}]
    sql = build_create_table_sql("ct_events", "x_raw", fields)
    assert sum(l.strip().startswith("company_code ") for l in sql.splitlines()) == 1
    cols, _ = event_to_row({"event_id": "e", "data": {"company_code": "01"}}, fields)
    assert cols.count("company_code") == 1


def test_alter_platform_columns_only_for_missing():
    sqls = build_alter_platform_columns_sql("ct_events", "t_raw", {"event_id", "source"})
    assert sqls == [
        "ALTER TABLE ct_events.t_raw ADD COLUMN IF NOT EXISTS tenant_id UInt16 DEFAULT 1 AFTER source",
        "ALTER TABLE ct_events.t_raw ADD COLUMN IF NOT EXISTS company_code "
        "LowCardinality(String) DEFAULT '' AFTER tenant_id",
    ]
    assert build_alter_platform_columns_sql("ct_events", "t_raw", {"tenant_id", "company_code"}) == []


def test_current_backfill_carries_platform_columns():
    sql = build_current_backfill_sql("ct_events", "Perform a Pick", CUR_FIELDS, None)
    assert "SELECT tenant_id, company_code, company, pick_qty, maint_timestamp, ingested_at AS version" in sql
