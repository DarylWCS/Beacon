"""Tests for event ordering and pacing delays."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timezone
import pytest
from pacer import order_events, compute_delays


def _ev(sec):
    return {"timestamp": datetime(2026, 1, 1, 0, 0, sec, tzinfo=timezone.utc)}


def test_order_events_sorts_ascending():
    evs = [_ev(30), _ev(10), _ev(20)]
    out = order_events(evs)
    assert [e["timestamp"].second for e in out] == [10, 20, 30]


def test_bulk_delays_all_zero():
    evs = order_events([_ev(0), _ev(10), _ev(40)])
    assert compute_delays(evs, "bulk", 1.0) == [0.0, 0.0, 0.0]


def test_paced_delays_are_gaps():
    evs = order_events([_ev(0), _ev(10), _ev(40)])
    assert compute_delays(evs, "paced", 1.0) == [0.0, 10.0, 30.0]


def test_paced_delays_scaled_by_speed():
    evs = order_events([_ev(0), _ev(10), _ev(40)])
    assert compute_delays(evs, "paced", 10.0) == [0.0, 1.0, 3.0]


def test_unknown_mode_raises():
    with pytest.raises(ValueError):
        compute_delays([_ev(0)], "warp", 1.0)


def test_bad_speed_raises():
    with pytest.raises(ValueError):
        compute_delays([_ev(0)], "paced", 0.0)


def test_empty_events_returns_empty():
    assert compute_delays([], "bulk", 1.0) == []
