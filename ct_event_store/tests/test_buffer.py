"""Tests for EventBuffer (size-and-time-thresholded flush)."""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from buffer import EventBuffer


def test_empty_buffer_does_not_flush():
    b = EventBuffer(batch_size=5, flush_interval_s=10)
    assert not b.should_flush(now=0.0)
    assert not b.should_flush(now=100.0)  # plenty of time passed but empty


def test_flushes_when_size_threshold_reached():
    b = EventBuffer(batch_size=3, flush_interval_s=10)
    b.add("m1", {"event_id": "e1"})
    b.add("m2", {"event_id": "e2"})
    assert not b.should_flush(now=0.5)
    b.add("m3", {"event_id": "e3"})
    assert b.should_flush(now=0.5)


def test_flushes_when_time_threshold_reached():
    b = EventBuffer(batch_size=100, flush_interval_s=10, now=lambda: 0.0)
    b.add("m1", {"event_id": "e1"})
    assert not b.should_flush(now=5.0)
    assert b.should_flush(now=10.0)
    assert b.should_flush(now=15.0)


def test_take_returns_buffer_contents_in_order():
    b = EventBuffer(batch_size=10, flush_interval_s=10)
    b.add("m1", {"event_id": "e1"})
    b.add("m2", {"event_id": "e2"})
    items = b.take()
    assert items == [("m1", {"event_id": "e1"}), ("m2", {"event_id": "e2"})]


def test_clear_empties_buffer_and_resets_timer():
    b = EventBuffer(batch_size=10, flush_interval_s=10, now=lambda: 0.0)
    b.add("m1", {"event_id": "e1"})
    b.clear(now=0.0)
    assert len(b) == 0
    # After clear, time threshold restarts
    assert not b.should_flush(now=5.0)
    assert b.should_flush(now=10.0)


def test_take_does_not_clear():
    """take() returns contents but does NOT clear — clear is explicit so the caller
    can leave the buffer intact if write_batch fails (the items will be retried)."""
    b = EventBuffer(batch_size=10, flush_interval_s=10)
    b.add("m1", {"event_id": "e1"})
    b.take()
    assert len(b) == 1


def test_len_reports_buffer_size():
    b = EventBuffer(batch_size=10, flush_interval_s=10)
    assert len(b) == 0
    b.add("m1", {"event_id": "e1"})
    b.add("m2", {"event_id": "e2"})
    assert len(b) == 2
