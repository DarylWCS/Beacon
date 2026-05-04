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
