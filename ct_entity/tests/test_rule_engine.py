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
