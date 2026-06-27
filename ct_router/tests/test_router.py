"""Tests for the pure routing decision."""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from router import decide_route, RouteDecision

PREFIX = "ct.events."
DLQ = "ct.events._dlq"


def test_valid_event_type_routes_to_typed_stream():
    d = decide_route({"event_type": "task_completed", "data": {}}, PREFIX, DLQ)
    assert isinstance(d, RouteDecision)
    assert d.stream == "ct.events.task_completed"
    assert d.reason is None


def test_none_event_is_dlq_invalid_json():
    d = decide_route(None, PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "invalid_json"


def test_non_dict_event_is_dlq():
    d = decide_route(["not", "a", "dict"], PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "not_a_json_object"


def test_missing_event_type_is_dlq():
    d = decide_route({"data": {}}, PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "missing_event_type"


def test_non_string_event_type_is_dlq():
    d = decide_route({"event_type": 123}, PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "missing_event_type"


def test_invalid_characters_event_type_is_dlq():
    for bad in ["Task_Completed", "task.completed", "task/completed", "task completed", "", "tâsk"]:
        d = decide_route({"event_type": bad}, PREFIX, DLQ)
        assert d.stream == DLQ, bad
        assert d.reason == "invalid_event_type", bad
