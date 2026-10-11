"""Tests for the pure row->event builder."""
import dataclasses
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timezone
from mapping import TableMapping
from builder import make_event_id, passes_filter, build_event


TM = TableMapping(
    name="scwt_task", file="SCWT_TASK.csv", event_type="task_completed",
    source="csnx.scwt_task", timestamp_column="COMPLETE_DATE",
    event_id_keys=["TASK_ID"],
    fields={"task_id": "TASK_ID", "employee_code": "EMPLOYEE_CODE", "complete_date": "COMPLETE_DATE"},
    row_filter=None,
)


def test_make_event_id_is_deterministic():
    a = make_event_id("task_completed", ["110"])
    b = make_event_id("task_completed", ["110"])
    c = make_event_id("task_completed", ["111"])
    assert a == b
    assert a != c
    assert len(a) == 36   # uuid string


def test_passes_filter_none_is_true():
    assert passes_filter(None, {"STATUS": "C"}) is True


def test_passes_filter_expression():
    assert passes_filter("STATUS == 'C'", {"STATUS": "C"}) is True
    assert passes_filter("STATUS == 'C'", {"STATUS": "X"}) is False


def test_passes_filter_bad_expr_is_false():
    assert passes_filter("STATUS ==", {"STATUS": "C"}) is False
    assert passes_filter("MISSING == 'C'", {"STATUS": "C"}) is False


def test_build_event_maps_fields_and_envelope():
    row = {"TASK_ID": "110", "EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "2026-04-11"}
    ev = build_event(row, TM)
    assert ev["event_type"] == "task_completed"
    assert ev["source"] == "csnx.scwt_task"
    assert ev["timestamp"] == datetime(2026, 4, 11, tzinfo=timezone.utc)
    assert ev["data"] == {"task_id": "110", "employee_code": "DJF", "complete_date": "2026-04-11"}
    assert ev["event_id"] == make_event_id("task_completed", ["110"])


def test_build_event_filtered_out_returns_none():
    tm = dataclasses.replace(TM, row_filter="EMPLOYEE_CODE == 'XXX'")
    row = {"TASK_ID": "110", "EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "2026-04-11"}
    assert build_event(row, tm) is None


def test_build_event_unparseable_timestamp_returns_none():
    row = {"TASK_ID": "110", "EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "nope"}
    assert build_event(row, TM) is None


def test_build_event_missing_id_key_uses_empty_string():
    row = {"EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "2026-04-11"}  # no TASK_ID
    ev = build_event(row, TM)
    assert ev["event_id"] == make_event_id("task_completed", [""])


def test_make_event_id_multi_key_format():
    # keys are joined with '|' after the event_type
    assert make_event_id("task_completed", ["110", "1"]) == make_event_id("task_completed", ["110", "1"])
    assert make_event_id("task_completed", ["110", "1"]) != make_event_id("task_completed", ["110", "2"])
    assert make_event_id("task_completed", ["11", "01"]) != make_event_id("task_completed", ["110", "1"])


def test_build_event_missing_timestamp_column_returns_none():
    row = {"TASK_ID": "110", "EMPLOYEE_CODE": "DJF"}  # no COMPLETE_DATE
    assert build_event(row, TM) is None


def test_build_event_stamps_tenant_and_company():
    row = {"TASK_ID": "110", "COMPLETE_DATE": "2026-04-11", "CPY_CD": " 01 "}
    ev = build_event(row, TM)
    assert ev["tenant_id"] == 1 and ev["company_code"] == "01"
    ev = build_event({"TASK_ID": "111", "COMPLETE_DATE": "2026-04-11"}, TM)
    assert ev["company_code"] == ""
