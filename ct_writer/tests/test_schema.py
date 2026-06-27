"""Tests for the pure schema/SQL/row-mapping helpers."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from schema import (
    ch_type, raw_table_name, build_create_table_sql,
    build_alter_add_column_sql, event_to_row, RESERVED,
)

FIELDS = [
    {"name": "task_id", "type": "number"},
    {"name": "employee_code", "type": "string"},
    {"name": "is_done", "type": "boolean"},
    {"name": "complete_date", "type": "date"},
]


def test_ch_type_mapping():
    assert ch_type("string") == "String"
    assert ch_type("number") == "Float64"
    assert ch_type("boolean") == "Bool"
    assert ch_type("date") == "DateTime64(3)"
    assert ch_type("unknown_falls_back") == "String"


def test_raw_table_name():
    assert raw_table_name("task_completed") == "task_completed_raw"


def test_create_table_sql_has_envelope_and_typed_columns():
    sql = build_create_table_sql("ct_events", "task_completed_raw", FIELDS)
    assert "CREATE TABLE IF NOT EXISTS ct_events.task_completed_raw" in sql
    assert "event_id String" in sql
    assert "timestamp DateTime64(3)" in sql
    assert "source LowCardinality(Nullable(String))" in sql
    assert "task_id Nullable(Float64)" in sql
    assert "employee_code Nullable(String)" in sql
    assert "is_done Nullable(Bool)" in sql
    assert "complete_date Nullable(DateTime64(3))" in sql
    assert "data String" in sql
    assert "ingested_at DateTime DEFAULT now()" in sql
    assert "ENGINE = ReplacingMergeTree(ingested_at)" in sql
    assert "PARTITION BY toYYYYMM(timestamp)" in sql
    assert "ORDER BY (event_id)" in sql


def test_alter_add_column_sql():
    sql = build_alter_add_column_sql("ct_events", "task_completed_raw", "new_field", "number")
    assert sql == ("ALTER TABLE ct_events.task_completed_raw "
                   "ADD COLUMN IF NOT EXISTS new_field Nullable(Float64)")


def test_event_to_row_maps_present_fields():
    event = {
        "event_id": "e1",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"task_id": 42, "employee_code": "DJF", "is_done": True, "complete_date": "2026-04-11"},
    }
    cols, row = event_to_row(event, FIELDS)
    assert cols == ["event_id", "timestamp", "source", "task_id", "employee_code", "is_done", "complete_date", "data"]
    assert row[0] == "e1"
    assert row[1] == "2026-04-11T13:24:55Z"
    assert row[2] == "csnx.scwt_task"
    assert row[3] == 42.0           # number coerced to float
    assert row[4] == "DJF"
    assert row[5] is True
    assert row[6] == "2026-04-11"
    assert json.loads(row[7]) == event   # data column = full event JSON


def test_event_to_row_absent_and_uncoercible_fields_become_null():
    event = {"event_id": "e2", "timestamp": "2026-04-11T00:00:00Z", "source": None,
             "data": {"task_id": "not-a-number"}}
    cols, row = event_to_row(event, FIELDS)
    # task_id present but uncoercible -> None; others absent -> None
    assert row[3] is None   # task_id
    assert row[4] is None   # employee_code absent
    assert row[5] is None   # is_done absent
    assert row[6] is None   # complete_date absent


def test_reserved_columns():
    assert RESERVED == {"event_id", "timestamp", "source", "data", "ingested_at"}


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
    assert row[5] is None  # is_done column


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
    assert row[3] is None   # task_id
    assert row[4] is None   # employee_code
    assert row[5] is None   # is_done
    assert row[6] is None   # complete_date
    # The data column (last) should still round-trip the full event
    assert json.loads(row[-1]) == event
