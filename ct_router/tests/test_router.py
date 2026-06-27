"""Tests for the pure routing decision."""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from router import decide_route, RouteDecision, slug

PREFIX = "ct.events."
DLQ = "ct.events._dlq"


# ---------------------------------------------------------------------------
# slug() unit tests
# ---------------------------------------------------------------------------

def test_slug_already_snake():
    assert slug("already_snake") == "already_snake"


def test_slug_shipment_line():
    assert slug("Shipment Line") == "shipment_line"


def test_slug_pr_arrived():
    assert slug("PR Arrived") == "pr_arrived"


def test_slug_empty_string():
    assert slug("") == ""


def test_slug_hash_only():
    assert slug("###") == ""


def test_slug_dots_and_slashes():
    assert slug("Task.Completed") == "task_completed"
    assert slug("task/completed") == "task_completed"
    assert slug("task completed") == "task_completed"


# ---------------------------------------------------------------------------
# decide_route() — happy paths
# ---------------------------------------------------------------------------

def test_valid_snake_case_routes():
    d = decide_route({"event_type": "task_completed", "data": {}}, PREFIX, DLQ)
    assert isinstance(d, RouteDecision)
    assert d.stream == "ct.events.task_completed"
    assert d.reason is None


def test_spaced_name_routes_slugified():
    d = decide_route({"event_type": "Shipment Line"}, PREFIX, DLQ)
    assert d.stream == "ct.events.shipment_line"
    assert d.reason is None


def test_perform_a_pick_routes():
    d = decide_route({"event_type": "Perform a Pick"}, PREFIX, DLQ)
    assert d.stream == "ct.events.perform_a_pick"
    assert d.reason is None


def test_pr_arrived_routes():
    d = decide_route({"event_type": "PR Arrived"}, PREFIX, DLQ)
    assert d.stream == "ct.events.pr_arrived"
    assert d.reason is None


def test_dot_separated_routes_slugified():
    d = decide_route({"event_type": "Task.Completed"}, PREFIX, DLQ)
    assert d.stream == "ct.events.task_completed"
    assert d.reason is None


def test_slash_separated_routes_slugified():
    d = decide_route({"event_type": "task/completed"}, PREFIX, DLQ)
    assert d.stream == "ct.events.task_completed"
    assert d.reason is None


def test_spaced_lower_routes_slugified():
    d = decide_route({"event_type": "task completed"}, PREFIX, DLQ)
    assert d.stream == "ct.events.task_completed"
    assert d.reason is None


# ---------------------------------------------------------------------------
# decide_route() — DLQ paths
# ---------------------------------------------------------------------------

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


def test_slug_empty_event_type_is_dlq():
    for bad in ["", "   ", "###", "!!!"]:
        d = decide_route({"event_type": bad}, PREFIX, DLQ)
        assert d.stream == DLQ, f"expected DLQ for {bad!r}"
        assert d.reason == "invalid_event_type", f"expected invalid_event_type for {bad!r}"
