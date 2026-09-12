"""TableBuffer flush rules with an injected clock."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from buffer import TableBuffer  # noqa: E402


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def _fill(b, feed_id, n, start=0):
    for i in range(n):
        b.add(feed_id, f"{start + i}-0", {"i": i})


def test_empty_is_never_ready():
    b = TableBuffer(10, 5.0, 100, now=Clock())
    assert b.ready() == []


def test_size_trigger():
    b = TableBuffer(3, 100.0, 1000, now=Clock())
    _fill(b, "a", 2)
    assert b.ready() == []
    _fill(b, "a", 1, start=2)
    assert b.ready() == ["a"]


def test_age_trigger_measured_from_first_row():
    c = Clock(0.0)
    b = TableBuffer(100, 5.0, 1000, now=c)
    _fill(b, "a", 1)
    c.t = 4.9
    _fill(b, "a", 1, start=1)  # a later row does not reset the age
    assert b.ready() == []
    c.t = 5.0
    assert b.ready() == ["a"]


def test_clear_resets_age():
    c = Clock(0.0)
    b = TableBuffer(100, 5.0, 1000, now=c)
    _fill(b, "a", 1)
    c.t = 5.0
    assert b.ready() == ["a"]
    b.clear("a")
    _fill(b, "a", 1)
    assert b.ready() == []  # new first_at is 5.0


def test_global_cap_flushes_largest_first_until_under_cap():
    b = TableBuffer(1000, 100.0, 100, now=Clock())
    _fill(b, "small", 10)
    _fill(b, "big", 60)
    _fill(b, "mid", 30)  # total 100 == cap
    due = b.ready()
    # flushing "big" brings projected total to 40 < 100; stop there
    assert due == ["big"]


def test_global_cap_keeps_adding_while_still_over():
    b = TableBuffer(1000, 100.0, 50, now=Clock())
    _fill(b, "a", 40)
    _fill(b, "b", 40)
    _fill(b, "c", 40)  # total 120
    due = b.ready()
    # 120 -> flush a (80, still >= 50) -> flush b (40 < 50) -> stop
    assert len(due) == 2
    assert set(due) <= {"a", "b", "c"}


def test_ready_orders_largest_first():
    c = Clock(0.0)
    b = TableBuffer(100, 5.0, 10_000, now=c)
    _fill(b, "x", 5)
    _fill(b, "y", 50)
    c.t = 10.0
    assert b.ready() == ["y", "x"]


def test_take_is_copy_and_clear_removes():
    b = TableBuffer(10, 5.0, 100, now=Clock())
    _fill(b, "a", 2)
    items = b.take("a")
    assert [m for m, _ in items] == ["0-0", "1-0"]
    items.clear()
    assert b.size("a") == 2
    b.clear("a")
    assert b.size("a") == 0 and b.total() == 0
