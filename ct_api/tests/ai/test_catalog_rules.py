"""Classification rules for the catalogue.

These decide what the assistant is told about ~10,000 columns. A wrong rule does not
fail loudly -- it is repeated confidently across the whole catalogue -- so the CSnx
judgements each get a case, with the real values in the comments.
"""
import pytest

from app.ai.catalog_rules import (
    GRAIN_BY_KIND, base_name, build_search_text, cast_hint_for, column_role,
    is_hidden, is_time_of_day, pick_domain, preferred_view_for, table_kind,
)

DOMAINS = [["*booking*", "inbound"], ["pr_*", "inbound"], ["*task*", "labour"],
           ["perform_a_pick*", "labour"], ["item_*", "master"], ["*plan_ship*", "outbound"]]


# ----------------------------------------------------------------- table kind

@pytest.mark.parametrize("db,name,engine,expected", [
    ("ct_events", "perform_a_pick_raw", "ReplacingMergeTree", "event_raw"),
    ("ct_events", "perform_a_pick_current", "ReplacingMergeTree", "event_current"),
    ("ct_master", "scwt_task_raw", "MergeTree", "master_raw"),
    ("ct_master", "scwt_task_current", "ReplacingMergeTree", "master_current"),
    ("ct_master", "v_scwt_task", "View", "master_view"),
    ("ct_master", "vh_scwt_task", "View", "master_view"),
    ("ct", "scwt_plan_ship_lin", "MergeTree", "batch"),
])
def test_table_kind(db, name, engine, expected):
    assert table_kind(db, name, engine) == expected


def test_every_kind_has_a_grain():
    for kind in ("event_raw", "event_current", "master_raw", "master_current",
                 "master_view", "batch"):
        assert GRAIN_BY_KIND.get(kind)


# ----------------------------------------------------------------- domain

def test_view_inherits_its_base_table_domain():
    """Views are the preferred read path; they must not fall through to 'other'."""
    assert pick_domain("scwt_task_current", DOMAINS) == "labour"
    assert pick_domain("v_scwt_task", DOMAINS) == "labour"
    assert pick_domain("vh_scwt_task", DOMAINS) == "labour"


def test_unmatched_table_lands_in_other():
    assert pick_domain("something_unexpected", DOMAINS) == "other"


def test_base_name_strips_view_prefixes_only():
    assert base_name("v_scwt_task") == "scwt_task"
    assert base_name("vh_scwt_task") == "scwt_task"
    assert base_name("scwt_task_current") == "scwt_task_current"


def test_hidden_patterns():
    assert is_hidden("events", ["events"]) is True
    assert is_hidden("perform_a_pick_raw", ["events"]) is False


# ----------------------------------------------------------------- column role

def test_meta_columns_are_never_dimensions():
    for name in ("event_id", "data", "ingested_at", "_commitseq", "is_deleted"):
        assert column_role(name, "String", set(), None) == "meta"


def test_entity_key_columns_are_keys():
    assert column_role("assignment", "Nullable(String)", {"assignment"}, None) == "key"


def test_numeric_columns_are_measures():
    assert column_role("pick_qty", "Nullable(Float64)", set(), None) == "measure"
    assert column_role("total_act_time", "Decimal(18, 4)", set(), None) == "measure"


def test_quantity_named_string_column_is_still_a_measure():
    """The pick_qty defect: a quantity the writer typed as String."""
    assert column_role("pick_qty", "Nullable(String)", set(), None) == "measure"


def test_plain_string_column_is_a_dimension():
    assert column_role("warehouse", "Nullable(String)", set(), None) == "dimension"


def test_date_typed_column_is_time():
    assert column_role("ship_date", "Nullable(Date)", set(), None) == "time"


# ----------------------------------------------------------------- time of day

def test_clock_time_beside_its_date_is_time_not_measure():
    """ct_master.scwt_task.complete_time holds '08:46:59' next to complete_date.

    Classifying it as a measure produced toFloat64OrNull(complete_time), which returns
    NULL on every row -- worse than no hint, because the model trusts it.
    """
    siblings = {"complete_date", "complete_time", "start_date", "start_time"}
    assert is_time_of_day("complete_time", "String", siblings) is True
    assert column_role("complete_time", "String", set(), None, siblings) == "time"


def test_duration_column_is_a_measure_not_a_clock_time():
    """total_act_time is Decimal(18,4) -- a real duration, and has no _date sibling."""
    siblings = {"total_act_time", "total_std_time", "total_tvl_time"}
    assert is_time_of_day("total_act_time", "Decimal(18, 4)", siblings) is False
    assert column_role("total_act_time", "Decimal(18, 4)", set(), None, siblings) == "measure"


def test_time_column_without_a_date_sibling_is_not_time_of_day():
    assert is_time_of_day("estimated_time", "String", {"estimated_time"}) is False


# ----------------------------------------------------------------- cast hints

def test_measure_stored_as_text_gets_a_numeric_cast():
    assert cast_hint_for("pick_qty", "Nullable(String)", "measure") == "toFloat64OrNull(pick_qty)"


def test_numeric_measure_needs_no_cast():
    assert cast_hint_for("pick_qty", "Nullable(Float64)", "measure") is None


def test_dimension_needs_no_cast():
    assert cast_hint_for("warehouse", "Nullable(String)", "dimension") is None


def test_clock_time_gets_a_combining_cast_not_a_numeric_one():
    siblings = {"complete_date", "complete_time"}
    hint = cast_hint_for("complete_time", "String", "time", siblings)
    assert hint == ("parseDateTimeBestEffortOrNull("
                    "concat(toString(complete_date), ' ', complete_time))")
    assert "toFloat64OrNull" not in hint


# ----------------------------------------------------------------- misc

def test_preferred_view_resolves_only_when_the_view_exists():
    names = {"scwt_task_current", "v_scwt_task", "scwt_task_raw"}
    assert preferred_view_for("ct_master", "scwt_task_current", names) == "ct_master.v_scwt_task"
    # vh_ does not exist in this set
    assert preferred_view_for("ct_master", "scwt_task_raw", names) is None
    assert preferred_view_for("ct", "scwt_plan_ship_lin", names) is None


def test_search_text_splits_identifiers():
    assert "pick" in build_search_text("perform_a_pick_raw")
    assert "ct" in build_search_text("ct_events.perform_a_pick_raw")
