"""shape_result: a stored-query result becomes the data a card type renders.

The convention (first non-numeric column is the label, numeric columns are series) is
what lets the assistant write plain SELECTs; the explicit shape is the escape hatch.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.atlas.query_shapes import ShapeError, resolve_shape, shape_result

COLS = ["day", "tasks", "picks"]
ROWS = [
    {"day": date(2026, 9, 12), "tasks": 10, "picks": Decimal("4.5")},
    {"day": date(2026, 9, 13), "tasks": 12, "picks": Decimal("6.0")},
    {"day": date(2026, 9, 14), "tasks": 15, "picks": Decimal("7.5")},
]


def test_convention_picks_first_non_numeric_as_label_and_numerics_as_values():
    assert resolve_shape(COLS, ROWS, None) == ("day", ["tasks", "picks"])


def test_explicit_shape_wins_and_is_checked_against_the_result():
    assert resolve_shape(COLS, ROWS, {"label": "day", "values": ["picks"]}) == ("day", ["picks"])
    with pytest.raises(ShapeError, match="nope"):
        resolve_shape(COLS, ROWS, {"values": ["nope"]})
    with pytest.raises(ShapeError, match="label column"):
        resolve_shape(COLS, ROWS, {"label": "missing"})


def test_line_has_one_series_per_numeric_column_named_from_columns_meta():
    out = shape_result("line", COLS, ROWS, None, [{"k": "tasks", "label": "Tasks"}])
    assert out["labels"] == ["2026-09-12", "2026-09-13", "2026-09-14"]
    assert out["series"][0] == {"name": "Tasks", "values": [10.0, 12.0, 15.0], "accent": True}
    assert out["series"][1] == {"name": "picks", "values": [4.5, 6.0, 7.5]}


def test_bar_and_donut_use_the_first_value_column():
    bar = shape_result("bar", ["status", "n"], [{"status": "C", "n": 3}, {"status": "R", "n": 1}])
    assert bar == {"labels": ["C", "R"], "values": [3.0, 1.0]}
    donut = shape_result("donut", ["status", "n"], [{"status": "C", "n": 3}, {"status": "R", "n": 1}])
    assert donut == {"segments": [{"name": "C", "value": 3.0}, {"name": "R", "value": 1.0}]}


def test_kpi_series_takes_last_row_as_value_and_the_rest_as_sparkline():
    out = shape_result("kpi", COLS, ROWS, {"values": ["tasks"], "unit": "tasks"})
    assert out["value"] == "15"
    assert out["unit"] == "tasks"
    assert out["spark"] == [10.0, 12.0, 15.0]
    assert out["delta"] == 25.0            # 12 -> 15
    assert out["deltaLabel"] == "vs previous"
    assert out["foot"] == "tasks"


def test_kpi_with_all_numeric_columns_has_no_label_by_convention():
    assert resolve_shape(["n", "n_prev"], [{"n": 1, "n_prev": 2}], None, "kpi") == (None, ["n", "n_prev"])
    # ...but a bar over an integer bucket still treats the first column as the label
    assert resolve_shape(["hour", "n"], [{"hour": 8, "n": 2}], None, "bar") == ("hour", ["n"])


def test_kpi_single_row_with_a_previous_column():
    out = shape_result("kpi", ["n", "n_prev"], [{"n": 1200, "n_prev": 1000}],
                       {"values": ["n"], "previous": "n_prev"},
                       [{"k": "n", "label": "Open tasks"}, {"k": "n_prev", "label": "yesterday"}])
    assert out["value"] == "1,200"
    assert out["delta"] == 20.0
    assert out["deltaLabel"] == "vs yesterday"
    assert out["spark"] == []
    assert out["foot"] == "Open tasks"


def test_kpi_formats_decimals_to_one_place_and_handles_an_empty_result():
    out = shape_result("kpi", ["avg_secs"], [{"avg_secs": Decimal("184.256")}])
    assert out["value"] == "184.3" and out["delta"] == 0.0
    empty = shape_result("kpi", ["avg_secs"], [])
    assert empty["value"] == "–" and empty["spark"] == []


def test_chart_without_a_numeric_column_is_a_shape_error():
    with pytest.raises(ShapeError, match="numeric column"):
        shape_result("bar", ["a", "b"], [{"a": "x", "b": "y"}])


def test_table_is_unchanged_strings_with_empty_for_null():
    out = shape_result("table", ["status", "n"], [{"status": None, "n": 3}],
                       None, [{"k": "status", "label": "Status"}, {"k": "n", "label": "N"}])
    assert out["cols"][0]["label"] == "Status"
    assert out["rows"] == [{"status": "", "n": "3"}]


def test_unknown_card_type_is_refused():
    with pytest.raises(ShapeError):
        shape_result("form", ["a"], [])


def test_kpi_value_has_one_decimal_place():
    from app.atlas.query_shapes import shape_result
    out = shape_result("kpi", ["n"], [{"n": 1600.7376}], None, None)
    assert out["value"] == "1,600.7"


# --------------------------------------------------------------------------- targets, bullet

def test_kpi_with_a_target_column_shows_the_variance():
    rows = [{"d": "2026-10-15", "picks": 90, "budget": 100}, {"d": "2026-10-16", "picks": 110, "budget": 100}]
    out = shape_result("kpi", ["d", "picks", "budget"], rows, {"target": "budget"})
    assert out["value"] == "110"
    assert (out["target"], out["variance"], out["variancePct"]) == (100.0, 10.0, 10.0)
    assert out["targetSpark"] == [100.0, 100.0] and out["spark"] == [90.0, 110.0]


def test_kpi_with_a_fixed_target():
    out = shape_result("kpi", ["n"], [{"n": 45}], {"target_value": 50})
    assert (out["target"], out["variance"], out["targetLabel"]) == (50.0, -5.0, "Target")


def test_line_draws_the_target_column_as_a_target_series():
    rows = [{"d": "a", "picks": 1, "budget": 2}, {"d": "b", "picks": 3, "budget": 2}]
    out = shape_result("line", ["d", "picks", "budget"], rows, {"target": "budget"})
    assert [s.get("role") for s in out["series"]] == [None, "target"]
    assert out["series"][1]["values"] == [2.0, 2.0]


def test_bar_passes_orientation_sort_and_target():
    out = shape_result("bar", ["c", "n"], [{"c": "x", "n": 1}], {"horizontal": True, "sort": "desc", "target_value": 5})
    assert (out["horizontal"], out["sort"], out["target"]) == (True, "desc", 5.0)


def test_bullet_rows_with_targets_and_bands():
    rows = [{"section": "01", "picks": 80, "budget": 100}, {"section": "02", "picks": 120, "budget": None}]
    out = shape_result("bullet", ["section", "picks", "budget"], rows,
                       {"target": "budget", "target_value": 90, "bands": [95, 60, 70], "good": "down"})
    assert out["lowerIsBetter"] is True
    assert out["rows"][0] == {"label": "01", "value": 80.0, "target": 100.0, "bands": [60.0, 70.0]}
    assert out["rows"][1]["target"] == 90.0         # no target in the row: the fixed one


def test_a_missing_target_column_is_a_shape_error():
    with pytest.raises(ShapeError, match="target column"):
        shape_result("kpi", ["n"], [{"n": 1}], {"target": "budget"})
