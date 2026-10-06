from datetime import datetime, timedelta

import pytest

from app.metrics.tz import ZoneError, validate_zone
from app.metrics.window import (
    Bucket, WindowError, bucket_count, bucket_floor, check_grain, last_year_bounds,
    parse_bucket, parse_span, window_bounds,
)

NOW = datetime(2026, 10, 3, 10, 42, 37)          # a Saturday, mid-hour


def test_parse_bucket_kinds():
    assert parse_bucket("1h") == Bucket("1h", "fixed", 3600)
    assert parse_bucket("1w").kind == "week" and parse_bucket("1M").kind == "month"
    for bad in ("2w", "3M", "0h", "x"):
        with pytest.raises(WindowError):
            parse_bucket(bad)


def test_bucket_count_calendar():
    assert bucket_count(parse_span("12w"), parse_bucket("1w")) == 12
    assert bucket_count(parse_span("84d"), parse_bucket("1w")) == 12
    assert bucket_count(parse_span("12M"), parse_bucket("1M")) == 12
    assert bucket_count(parse_span("24h"), parse_bucket("1h")) == 24
    for w, b in (("10d", "1w"), ("90d", "1M"), ("3M", "1d")):
        with pytest.raises(WindowError):
            bucket_count(parse_span(w), parse_bucket(b))


def test_floor_matches_clickhouse_alignment():
    assert bucket_floor(NOW, parse_bucket("1h")) == datetime(2026, 10, 3, 10, 0)
    assert bucket_floor(NOW, parse_bucket("15m")) == datetime(2026, 10, 3, 10, 30)
    assert bucket_floor(NOW, parse_bucket("1d")) == datetime(2026, 10, 3)
    assert bucket_floor(NOW, parse_bucket("1w")) == datetime(2026, 9, 28)          # Monday
    assert bucket_floor(NOW, parse_bucket("1M")) == datetime(2026, 10, 1)


def test_bounds_include_the_partial_bucket_and_compare_to_the_same_point():
    b = window_bounds(NOW, parse_span("24h"), parse_bucket("1h"))
    assert b.cur_end == datetime(2026, 10, 3, 11, 0)
    assert b.cur_start == datetime(2026, 10, 2, 11, 0)
    assert b.partial is True
    assert b.elapsed == timedelta(hours=23, minutes=42)                     # seconds dropped
    assert b.prev_start == datetime(2026, 10, 1, 11, 0)
    assert b.prev_end == datetime(2026, 10, 2, 10, 42)                      # not 11:00


def test_bounds_are_stable_within_a_minute():
    a = window_bounds(datetime(2026, 10, 3, 10, 42, 1), parse_span("24h"), parse_bucket("1h"))
    b = window_bounds(datetime(2026, 10, 3, 10, 42, 59), parse_span("24h"), parse_bucket("1h"))
    assert a == b


def test_monthly_bounds():
    b = window_bounds(NOW, parse_span("12M"), parse_bucket("1M"))
    assert (b.cur_start, b.cur_end) == (datetime(2025, 11, 1), datetime(2026, 11, 1))
    assert b.prev_start == datetime(2024, 11, 1)


def test_last_year_handles_29_february():
    b = window_bounds(datetime(2028, 3, 1, 9, 30), parse_span("2d"), parse_bucket("1d"))
    assert b.cur_start == datetime(2028, 2, 29)
    ly_start, ly_end = last_year_bounds(b)
    assert ly_start == datetime(2027, 2, 28)
    assert ly_end == ly_start + b.elapsed


def test_grain():
    check_grain(parse_bucket("1h"), "1h")
    check_grain(parse_bucket("1d"), "1h")
    check_grain(parse_bucket("1w"), "1d")
    with pytest.raises(WindowError, match="finer than the measure's detail level 1d"):
        check_grain(parse_bucket("1h"), "1d")
    with pytest.raises(WindowError):
        check_grain(parse_bucket("15m"), "1h")


def test_zones():
    assert validate_zone("Africa/Johannesburg") == "Africa/Johannesburg"
    assert validate_zone("UTC") == "UTC"
    with pytest.raises(ZoneError, match="daylight saving"):
        validate_zone("Europe/London")
    with pytest.raises(ZoneError, match="unknown"):
        validate_zone("Nowhere/Town")
