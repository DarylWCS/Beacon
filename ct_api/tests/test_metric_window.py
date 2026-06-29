from datetime import datetime, timedelta, timezone
import pytest
from app.metrics.window import (
    parse_duration, bucket_count, window_bounds, to_spark, pct_change,
    first_scalar, WindowError,
)


def test_parse_duration_units():
    assert parse_duration("30s") == timedelta(seconds=30)
    assert parse_duration("15m") == timedelta(minutes=15)
    assert parse_duration("24h") == timedelta(hours=24)
    assert parse_duration("7d") == timedelta(days=7)
    assert parse_duration("2w") == timedelta(weeks=2)


@pytest.mark.parametrize("bad", ["", "h", "10", "10x", "-5h", "1.5h", "h10"])
def test_parse_duration_rejects_bad(bad):
    with pytest.raises(WindowError):
        parse_duration(bad)


def test_bucket_count_exact_multiple():
    assert bucket_count(timedelta(hours=24), timedelta(hours=1)) == 24
    assert bucket_count(timedelta(days=7), timedelta(days=1)) == 7


def test_bucket_count_rejects_non_multiple_or_zero():
    with pytest.raises(WindowError):
        bucket_count(timedelta(hours=24), timedelta(hours=5))
    with pytest.raises(WindowError):
        bucket_count(timedelta(hours=1), timedelta(0))
    with pytest.raises(WindowError):
        bucket_count(timedelta(0), timedelta(hours=1))


def test_window_bounds():
    now = datetime(2026, 6, 28, 12, 0, tzinfo=timezone.utc)
    prev_start, cur_start, end = window_bounds(now, timedelta(hours=24))
    assert end == now
    assert cur_start == now - timedelta(hours=24)
    assert prev_start == now - timedelta(hours=48)


def test_to_spark_pads_and_truncates():
    # value is the 2nd column; None -> 0.0
    rows = [("b1", 5), ("b2", None), ("b3", 7)]
    assert to_spark(rows, 5) == [0.0, 0.0, 5.0, 0.0, 7.0]
    assert to_spark(rows, 2) == [0.0, 7.0]


def test_pct_change():
    assert pct_change(110, 100) == 10.0
    assert pct_change(90, 100) == -10.0
    assert pct_change(100, 0) is None
    assert pct_change(100, None) is None
    assert pct_change(None, 100) is None


def test_first_scalar():
    assert first_scalar([(42,)]) == 42.0
    assert first_scalar([]) == 0.0
    assert first_scalar([(None,)], default=3.0) == 3.0


def test_to_labels_iso_and_truncate():
    from app.metrics.window import to_labels
    rows = [
        (datetime(2026, 6, 28, 10, 0, tzinfo=timezone.utc), 1),
        (datetime(2026, 6, 28, 11, 0, tzinfo=timezone.utc), 2),
        (datetime(2026, 6, 28, 12, 0, tzinfo=timezone.utc), 3)
    ]
    out = to_labels(rows, 3)
    assert out == ["2026-06-28T10:00:00+00:00", "2026-06-28T11:00:00+00:00", "2026-06-28T12:00:00+00:00"]
    assert to_labels(rows, 2) == ["2026-06-28T11:00:00+00:00", "2026-06-28T12:00:00+00:00"]


def test_to_labels_pads_front_when_short():
    from app.metrics.window import to_labels
    rows = [("b1", 1)]
    assert to_labels(rows, 3) == ["", "", "b1"]
