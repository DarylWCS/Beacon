"""A csv seed passes every value as text; the Date/DateTime64 coercers must parse it."""
from datetime import date, datetime

from sinks.clickhouse import _coerce_date, _coerce_datetime

def test_date_text_is_parsed():
    assert _coerce_date("2025-07-21") == date(2025, 7, 21)

def test_date_text_sentinel_is_clamped():
    assert _coerce_date("0001-01-01") == date(1970, 1, 1)
    assert _coerce_date("9999-12-31") == date(2149, 6, 6)

def test_date_none_stays_none():
    assert _coerce_date(None) is None

def test_datetime_text_is_parsed():
    assert _coerce_datetime("2026-09-29 10:15:30.123456") == datetime(2026, 9, 29, 10, 15, 30, 123456)

def test_datetime_text_sentinel_is_clamped():
    assert _coerce_datetime("0001-01-01 00:00:00") == datetime(1900, 1, 1)
