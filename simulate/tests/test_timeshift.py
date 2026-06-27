"""Tests for timestamp parsing, global shift, and ISO formatting."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timedelta, timezone
import pytest
from timeshift import parse_ts, compute_shift, iso_z


def test_parse_ts_iso():
    dt = parse_ts("2026-04-11T13:24:55Z")
    assert dt == datetime(2026, 4, 11, 13, 24, 55, tzinfo=timezone.utc)


def test_parse_ts_date_only():
    dt = parse_ts("2026-04-11")
    assert dt == datetime(2026, 4, 11, 0, 0, 0, tzinfo=timezone.utc)


def test_parse_ts_none_and_garbage():
    assert parse_ts(None) is None
    assert parse_ts("") is None
    assert parse_ts("not-a-date") is None


def test_compute_shift():
    a = datetime(2026, 1, 1, tzinfo=timezone.utc)
    b = datetime(2026, 1, 3, tzinfo=timezone.utc)
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    delta = compute_shift([a, b], now)
    assert delta == now - b           # anchored to the latest timestamp


def test_compute_shift_empty_raises():
    with pytest.raises(ValueError):
        compute_shift([], datetime(2026, 6, 27, tzinfo=timezone.utc))


def test_iso_z():
    dt = datetime(2026, 4, 11, 13, 24, 55, tzinfo=timezone.utc)
    assert iso_z(dt) == "2026-04-11T13:24:55.000000Z"
