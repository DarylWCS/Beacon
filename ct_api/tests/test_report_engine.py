"""Report engine: definitions, criteria values and the SQL a report runs (no I/O)."""
from datetime import date, datetime

import pytest

from app.ai.sql_guard import validate_sql
from app.reports.engine import (
    ReportError, build, build_options, cell, check_definition, infer_columns,
    resolve_date_range, resolve_values,
)

TODAY = date(2026, 10, 10)          # a Saturday
SQL = "SELECT warehouse_code AS warehouse, ship_date, qty FROM ct_reporting.dv_x"
COLS = [{"k": "warehouse"}, {"k": "ship_date"}, {"k": "qty"}]


@pytest.mark.parametrize("preset,start,end", [
    ("today", date(2026, 10, 10), date(2026, 10, 11)),
    ("yesterday", date(2026, 10, 9), date(2026, 10, 10)),
    ("last_7_days", date(2026, 10, 4), date(2026, 10, 11)),
    ("this_week", date(2026, 10, 5), date(2026, 10, 11)),
    ("last_week", date(2026, 9, 28), date(2026, 10, 5)),
    ("this_month", date(2026, 10, 1), date(2026, 10, 11)),
    ("last_month", date(2026, 9, 1), date(2026, 10, 1)),
])
def test_date_presets_are_half_open_local_days(preset, start, end):
    assert resolve_date_range(preset, TODAY) == (start, end)


def test_custom_range_includes_the_last_day():
    assert resolve_date_range({"from": "2026-10-01", "to": "2026-10-03"}, TODAY) == (
        date(2026, 10, 1), date(2026, 10, 4))
    with pytest.raises(ReportError):
        resolve_date_range({"from": "2026-10-03", "to": "2026-10-01"}, TODAY)


def test_column_criteria_filter_the_output_with_bound_values():
    params = [{"name": "wh", "label": "Warehouse", "type": "select", "column": "warehouse"},
              {"name": "when", "label": "Ship date", "type": "date_range", "column": "ship_date"},
              {"name": "q", "label": "Qty", "type": "number", "column": "qty"}]
    values = resolve_values(params, {"wh": "02", "when": "yesterday", "q": "5"}, TODAY)
    b = build(SQL, params, values, columns=COLS, sort={"column": "qty", "dir": "desc"}, limit=50)
    assert "toString(`warehouse`) = {fc_wh:String}" in b.sql
    assert "`ship_date` >= {fc_when_from:DateTime} AND `ship_date` < {fc_when_to:DateTime}" in b.sql
    assert "`qty` = {fc_q:Float64}" in b.sql
    assert b.sql.endswith("ORDER BY `qty` DESC\nLIMIT 51 OFFSET 0")
    assert b.params == {"fc_wh": "02", "fc_when_from": datetime(2026, 10, 9),
                        "fc_when_to": datetime(2026, 10, 10), "fc_q": 5}
    assert b.applied == {"wh": "02", "when": "2026-10-09", "q": 5}
    assert "02" not in b.sql                       # values are never in the text
    validate_sql(b.sql, {"ct_reporting.dv_x"}, max_limit=51)   # and the guard accepts it


def test_text_criterion_is_a_case_insensitive_contains():
    params = [{"name": "item", "label": "Item", "type": "text", "column": "warehouse"}]
    b = build(SQL, params, resolve_values(params, {"item": "abc"}, TODAY), columns=COLS,
              sort=None, limit=10)
    assert "positionCaseInsensitiveUTF8(toString(`warehouse`), {fc_item:String}) > 0" in b.sql


def test_an_empty_optional_criterion_is_left_out():
    params = [{"name": "wh", "label": "Warehouse", "type": "select", "column": "warehouse"}]
    b = build(SQL, params, resolve_values(params, {"wh": ""}, TODAY), columns=COLS, sort=None, limit=10)
    assert "WHERE" not in b.sql and b.params == {}


def test_placeholder_criteria_bind_inside_the_sql():
    sql = ("SELECT employee, sum(q) AS q FROM ct_reporting.dv_x "
           "WHERE ts >= {period_from:DateTime} AND ts < {period_to:DateTime} GROUP BY employee")
    params = [{"name": "period", "label": "Period", "type": "date_range", "required": True,
               "default": "today"}]
    check_definition(sql, params)
    b = build(sql, params, resolve_values(params, {}, TODAY), columns=None, sort=None, limit=10)
    assert b.params == {"period_from": datetime(2026, 10, 10), "period_to": datetime(2026, 10, 11)}
    validate_sql(b.sql, {"ct_reporting.dv_x"}, max_limit=11)


@pytest.mark.parametrize("sql,params,message", [
    ("SELECT 1 FROM ct_reporting.dv_x", [{"name": "p", "label": "P", "type": "text", "required": True}],
     "must use {p:...}"),
    ("SELECT 1 FROM ct_reporting.dv_x WHERE a = {p:String}", [], "no criterion provides it"),
    ("SELECT 1 FROM ct_reporting.dv_x WHERE a = {p:String}",
     [{"name": "p", "label": "P", "type": "text"}], "needs a default or must be required"),
    (SQL, [{"name": "a", "label": "A", "type": "text", "column": "x"},
           {"name": "a", "label": "B", "type": "text", "column": "x"}], "same name"),
    (SQL, [{"name": "fc_a", "label": "A", "type": "text", "column": "x"}], "may not start with"),
])
def test_definitions_that_could_never_run(sql, params, message):
    with pytest.raises(ReportError, match=message):
        check_definition(sql, params)


def test_column_criteria_and_sort_must_name_a_returned_column():
    params = [{"name": "a", "label": "A", "type": "text", "column": "nope"}]
    with pytest.raises(ReportError, match="does not return"):
        check_definition(SQL, params, COLS)
    with pytest.raises(ReportError, match="cannot sort"):
        build(SQL, [], {}, columns=COLS, sort={"column": "x; DROP"}, limit=1)


def test_required_and_typed_values():
    params = [{"name": "n", "label": "Qty", "type": "number", "column": "qty", "required": True}]
    with pytest.raises(ReportError, match="Qty is required"):
        resolve_values(params, {}, TODAY)
    with pytest.raises(ReportError, match="not a number"):
        resolve_values(params, {"n": "lots"}, TODAY)
    with pytest.raises(ReportError, match="unknown criteria"):
        resolve_values(params, {"n": 1, "zzz": 2}, TODAY)
    assert resolve_values(params, {}, TODAY, for_describe=True) == {"n": 0}


def test_options_query_lists_distinct_values_without_the_filters():
    params = [{"name": "wh", "label": "W", "type": "select", "column": "warehouse"}]
    b = build_options(SQL, params, {"wh": "01"}, "warehouse")
    assert b.sql.startswith("SELECT DISTINCT toString(`warehouse`) AS v FROM (")
    assert "fc_wh" not in b.sql and b.params == {}


def test_infer_columns_keeps_edits():
    cols = infer_columns(("warehouse", "qty", "ship_date", "done", "pct"),
                         ("LowCardinality(String)", "Int32", "Date", "Nullable(DateTime)", "Decimal(9, 1)"),
                         existing=[{"k": "qty", "label": "Cases", "format": "integer", "align": "right"}])
    assert [c["format"] for c in cols] == ["text", "integer", "date", "datetime", "decimal"]
    assert cols[1]["label"] == "Cases" and cols[2]["label"] == "Ship date"
    assert cols[4]["align"] == "right"


def test_cells_are_json_safe():
    from decimal import Decimal
    assert cell(Decimal("1.50")) == 1.5
    assert cell(date(2026, 10, 1)) == "2026-10-01"
    assert cell(datetime(2026, 10, 1, 8, 5)) == "2026-10-01 08:05:00"
