"""Tests for the entity rule engine."""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rule_engine import nested_get


def test_nested_get_top_level():
    event = {"timestamp": "2026-04-11T13:24:55Z", "data": {}}
    assert nested_get(event, "timestamp") == "2026-04-11T13:24:55Z"


def test_nested_get_nested():
    event = {"data": {"order_id": "ORD-1", "qty": 7}}
    assert nested_get(event, "data.order_id") == "ORD-1"
    assert nested_get(event, "data.qty") == 7


def test_nested_get_missing_returns_none():
    event = {"data": {}}
    assert nested_get(event, "data.nope") is None
    assert nested_get(event, "no.such.path") is None


def test_nested_get_traverses_through_non_dict_returns_none():
    event = {"data": {"qty": 7}}
    # qty is an int; trying to traverse into it should return None, not raise
    assert nested_get(event, "data.qty.something") is None


from tracker_loader import ColumnRuleSource
from rule_engine import resolve_source, SourceResolutionError


def test_resolve_source_literal():
    src = ColumnRuleSource(kind="literal", value=1)
    assert resolve_source(src, {"data": {}}) == 1


def test_resolve_source_event_field():
    src = ColumnRuleSource(kind="event_field", field="data.qty")
    assert resolve_source(src, {"data": {"qty": 5}}) == 5


def test_resolve_source_event_field_missing_raises():
    src = ColumnRuleSource(kind="event_field", field="data.nope")
    try:
        resolve_source(src, {"data": {}})
    except SourceResolutionError:
        return
    raise AssertionError("expected SourceResolutionError")


def test_resolve_source_event_timestamp():
    src = ColumnRuleSource(kind="event_timestamp")
    assert resolve_source(src, {"timestamp": "2026-04-11T13:24:55Z"}) == "2026-04-11T13:24:55Z"


def test_resolve_source_event_timestamp_missing_raises():
    src = ColumnRuleSource(kind="event_timestamp")
    try:
        resolve_source(src, {})
    except SourceResolutionError:
        return
    raise AssertionError("expected SourceResolutionError")


def test_resolve_source_unknown_kind_raises():
    src = ColumnRuleSource(kind="bogus")
    try:
        resolve_source(src, {})
    except SourceResolutionError:
        return
    raise AssertionError("expected SourceResolutionError")


from rule_engine import coerce_value, TypeCoercionError


def test_coerce_string():
    assert coerce_value(123, "string") == "123"
    assert coerce_value("abc", "string") == "abc"


def test_coerce_integer_from_string():
    assert coerce_value("42", "integer") == 42


def test_coerce_integer_from_int():
    assert coerce_value(42, "integer") == 42


def test_coerce_integer_bad_string_raises():
    try:
        coerce_value("not-a-number", "integer")
    except TypeCoercionError:
        return
    raise AssertionError("expected TypeCoercionError")


def test_coerce_decimal_returns_string_form():
    # Decimal is stored as a string in JSON to preserve precision
    out = coerce_value("19.95", "decimal")
    assert out == "19.95"
    out2 = coerce_value(19.95, "decimal")
    assert isinstance(out2, str)
    # Allow standard repr; just sanity-check the prefix
    assert out2.startswith("19.95") or out2.startswith("19.94")


def test_coerce_timestamp_passes_iso_string():
    assert coerce_value("2026-04-11T13:24:55Z", "timestamp") == "2026-04-11T13:24:55+00:00"
    assert coerce_value("2026-04-11T13:24:55+00:00", "timestamp") == "2026-04-11T13:24:55+00:00"


def test_coerce_timestamp_bad_raises():
    try:
        coerce_value("not-a-date", "timestamp")
    except TypeCoercionError:
        return
    raise AssertionError("expected TypeCoercionError")


def test_coerce_boolean():
    assert coerce_value(True, "boolean") is True
    assert coerce_value("true", "boolean") is True
    assert coerce_value("false", "boolean") is False
    assert coerce_value("1", "boolean") is True
    assert coerce_value("0", "boolean") is False
    assert coerce_value(1, "boolean") is True
    assert coerce_value(0, "boolean") is False


def test_coerce_unknown_type_raises():
    try:
        coerce_value("x", "bogus_type")
    except TypeCoercionError:
        return
    raise AssertionError("expected TypeCoercionError")


from rule_engine import apply_op


def test_apply_op_set_replaces_existing():
    out = apply_op({"x": "old"}, "x", "set", "new", "string")
    assert out == {"x": "new"}


def test_apply_op_set_creates_new_column():
    out = apply_op({}, "x", "set", "v", "string")
    assert out == {"x": "v"}


def test_apply_op_set_first_writes_when_missing():
    out = apply_op({}, "created_at", "set_first", "2026-04-11T13:24:55+00:00", "timestamp")
    assert out == {"created_at": "2026-04-11T13:24:55+00:00"}


def test_apply_op_set_first_writes_when_null():
    out = apply_op({"created_at": None}, "created_at", "set_first", "2026-04-11T00:00:00+00:00", "timestamp")
    assert out == {"created_at": "2026-04-11T00:00:00+00:00"}


def test_apply_op_set_first_does_not_overwrite_existing():
    out = apply_op({"created_at": "2026-04-11T13:24:55+00:00"}, "created_at", "set_first",
                   "2026-04-12T00:00:00+00:00", "timestamp")
    assert out == {"created_at": "2026-04-11T13:24:55+00:00"}


def test_apply_op_increment_from_zero():
    out = apply_op({}, "n", "increment", 1, "integer")
    assert out == {"n": 1}


def test_apply_op_increment_existing():
    out = apply_op({"n": 4}, "n", "increment", 3, "integer")
    assert out == {"n": 7}


def test_apply_op_increment_decimal():
    out = apply_op({"total": "10.50"}, "total", "increment", "2.25", "decimal")
    assert out == {"total": "12.75"}


def test_apply_op_max_first_value():
    out = apply_op({}, "peak", "max", 5, "integer")
    assert out == {"peak": 5}


def test_apply_op_max_higher_replaces():
    out = apply_op({"peak": 5}, "peak", "max", 8, "integer")
    assert out == {"peak": 8}


def test_apply_op_max_lower_keeps_existing():
    out = apply_op({"peak": 5}, "peak", "max", 3, "integer")
    assert out == {"peak": 5}


def test_apply_op_min_first_value():
    out = apply_op({}, "low", "min", 5, "integer")
    assert out == {"low": 5}


def test_apply_op_min_lower_replaces():
    out = apply_op({"low": 5}, "low", "min", 2, "integer")
    assert out == {"low": 2}


def test_apply_op_min_higher_keeps_existing():
    out = apply_op({"low": 5}, "low", "min", 8, "integer")
    assert out == {"low": 5}


def test_apply_op_unknown_op_raises():
    try:
        apply_op({}, "x", "bogus_op", 1, "integer")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_apply_op_does_not_mutate_input():
    original = {"n": 1}
    apply_op(original, "n", "increment", 1, "integer")
    assert original == {"n": 1}


from tracker_loader import ColumnRule, EntityColumn
from rule_engine import apply_rules_to_data


def _col(name, type_, rules):
    return EntityColumn(name=name, type=type_, rules=rules)


def test_apply_rules_to_data_increment():
    cols = {"n": _col("n", "integer", [])}
    rules = [("n", ColumnRule(
        event_type="pick", op="increment",
        source=ColumnRuleSource(kind="literal", value=1),
    ))]
    out = apply_rules_to_data({}, {"data": {}}, rules, cols)
    assert out == {"n": 1}


def test_apply_rules_to_data_set_first_then_set():
    cols = {
        "created_at": _col("created_at", "timestamp", []),
        "last_status": _col("last_status", "string", []),
    }
    rules = [
        ("created_at", ColumnRule(
            event_type="ord", op="set_first",
            source=ColumnRuleSource(kind="event_timestamp"),
        )),
        ("last_status", ColumnRule(
            event_type="ord", op="set",
            source=ColumnRuleSource(kind="event_field", field="data.status"),
        )),
    ]
    event = {"timestamp": "2026-04-11T13:24:55Z", "data": {"status": "OPEN"}}
    out = apply_rules_to_data({}, event, rules, cols)
    assert out == {
        "created_at": "2026-04-11T13:24:55+00:00",
        "last_status": "OPEN",
    }


def test_apply_rules_to_data_skips_rule_with_missing_field():
    """If one rule's source is missing, that rule is skipped but others apply."""
    cols = {
        "always": _col("always", "integer", []),
        "sometimes": _col("sometimes", "string", []),
    }
    rules = [
        ("always", ColumnRule(
            event_type="x", op="increment",
            source=ColumnRuleSource(kind="literal", value=1),
        )),
        ("sometimes", ColumnRule(
            event_type="x", op="set",
            source=ColumnRuleSource(kind="event_field", field="data.missing"),
        )),
    ]
    out = apply_rules_to_data({}, {"data": {}}, rules, cols)
    assert out == {"always": 1}
    assert "sometimes" not in out


def test_apply_rules_to_data_skips_rule_with_bad_coercion():
    cols = {"n": _col("n", "integer", [])}
    rules = [("n", ColumnRule(
        event_type="x", op="set",
        source=ColumnRuleSource(kind="event_field", field="data.bad"),
    ))]
    out = apply_rules_to_data({}, {"data": {"bad": "not-a-number"}}, rules, cols)
    # The rule is skipped because "not-a-number" can't coerce to integer
    assert out == {}


def test_apply_rules_to_data_does_not_mutate_input():
    cols = {"n": _col("n", "integer", [])}
    rules = [("n", ColumnRule(
        event_type="x", op="increment",
        source=ColumnRuleSource(kind="literal", value=1),
    ))]
    original = {"n": 5}
    apply_rules_to_data(original, {"data": {}}, rules, cols)
    assert original == {"n": 5}


from rule_engine import compose_entity_key


def test_compose_entity_key_single_path():
    event = {"data": {"order_id": "ORD-1"}}
    assert compose_entity_key(event, ["data.order_id"], ":") == "ORD-1"


def test_compose_entity_key_two_paths_default_sep():
    event = {"data": {"warehouse_id": "WH1", "order_id": "ORD-1"}}
    assert compose_entity_key(event, ["data.warehouse_id", "data.order_id"], ":") == "WH1:ORD-1"


def test_compose_entity_key_custom_separator():
    event = {"data": {"warehouse_id": "WH1", "order_id": "ORD-1"}}
    assert compose_entity_key(event, ["data.warehouse_id", "data.order_id"], "|") == "WH1|ORD-1"


def test_compose_entity_key_three_paths():
    event = {"data": {"a": "X", "b": "Y", "c": "Z"}}
    assert compose_entity_key(event, ["data.a", "data.b", "data.c"], "-") == "X-Y-Z"


def test_compose_entity_key_missing_component_returns_none():
    event = {"data": {"warehouse_id": "WH1"}}
    # order_id is missing -> the whole composite is invalid
    assert compose_entity_key(event, ["data.warehouse_id", "data.order_id"], ":") is None


def test_compose_entity_key_empty_string_component_returns_none():
    event = {"data": {"warehouse_id": "WH1", "order_id": ""}}
    # Empty-string component is treated the same as missing
    assert compose_entity_key(event, ["data.warehouse_id", "data.order_id"], ":") is None


def test_compose_entity_key_no_paths_returns_none():
    event = {"data": {"order_id": "ORD-1"}}
    assert compose_entity_key(event, [], ":") is None


def test_compose_entity_key_coerces_components_to_string():
    event = {"data": {"warehouse_id": 5, "order_id": 12345}}
    # Numeric components should be stringified for the composite
    assert compose_entity_key(event, ["data.warehouse_id", "data.order_id"], ":") == "5:12345"
