"""The dispatcher that keeps up to CSV_WORKERS feeds running, largest drop first.

Driven with a fake executor whose futures the test completes by hand, so nothing here
starts a process.
"""

import os
import sys
import threading
from concurrent.futures import Future

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from feeds import CsvFeed  # noqa: E402
from service import Dispatcher, InlineExecutor  # noqa: E402


def feed(fid: str) -> CsvFeed:
    return CsvFeed(
        id=fid, name=f"T_{fid}", source_schema="CSV", source_table=fid, file=f"{fid}.csv",
        delimiter=",", encoding="utf-8", null_token="", business_date_from="filename",
        primary_key_columns=("K",), source_columns=("K",),
    )


class FakeExecutor:
    """Records submissions; each returns a Future the test resolves."""

    def __init__(self):
        self.submitted: list[tuple[str, str]] = []
        self.futures: dict[str, Future] = {}

    def submit(self, fn, f, mode):
        fut = Future()
        self.submitted.append((f.id, mode))
        self.futures[f.id] = fut
        return fut

    def finish(self, fid, result=None, exc=None):
        if exc is not None:
            self.futures[fid].set_exception(exc)
        else:
            self.futures[fid].set_result(result or {"status": "success"})


SIZES = {"a": 10, "b": 50, "c": 30, "d": 40, "e": 20}
FEEDS = [feed(k) for k in SIZES]


@pytest.fixture
def setup():
    ex = FakeExecutor()
    statuses = []
    stop = threading.Event()
    d = Dispatcher(ex, 2, run_fn=lambda f, m: None,
                   write_status=lambda f, **kw: statuses.append((f.id, kw)),
                   size_of=lambda f: SIZES.get(f.id, 0), stop_event=stop)
    return d, ex, statuses, stop


always = lambda f: True  # noqa: E731


def needs_until_done(d):
    """needs_run as the service sees it: a feed that succeeded has advanced its baseline
    and needs no run; one that failed still does."""
    return lambda f: not any(done.id == f.id and ok for done, ok, _ in d.finished)


def test_submits_the_two_largest_first(setup):
    d, ex, _, _ = setup
    assert [f.id for f in d.tick(FEEDS, always)] == ["b", "d"]
    assert ex.submitted == [("b", "process"), ("d", "process")]


def test_never_submits_a_feed_already_in_flight(setup):
    d, ex, _, _ = setup
    d.tick(FEEDS, always)
    d.tick(FEEDS, always)                 # needs_run is still true for b and d
    assert [fid for fid, _ in ex.submitted] == ["b", "d"]
    with pytest.raises(RuntimeError, match="already in flight"):
        d.submit(FEEDS[1])


def test_a_freed_slot_takes_the_next_largest(setup):
    d, ex, _, _ = setup
    d.tick(FEEDS, always)
    ex.finish("b")
    assert d.any_done()
    assert [f.id for f in d.tick(FEEDS, needs_until_done(d))] == ["c"]
    assert set(d.in_flight) == {"d", "c"}
    assert d.finished[0][0].id == "b" and d.finished[0][1] is True


def test_nothing_is_submitted_after_stop(setup):
    d, ex, _, stop = setup
    d.stop()
    assert stop.is_set()
    assert d.tick(FEEDS, always) == []
    assert ex.submitted == []


def test_a_failed_feed_writes_an_error_status_and_frees_its_slot(setup):
    d, ex, statuses, _ = setup
    d.tick(FEEDS, always)
    ex.finish("b", exc=ValueError("bad row"))
    d.tick(FEEDS, always)
    assert statuses == [("b", {"action": "error", "error": "bad row"})]
    assert d.finished[0][0].id == "b" and d.finished[0][1] is False
    assert len(d.in_flight) == 2                    # its slot was refilled at once


def test_a_failed_feed_waits_one_scan_interval_before_retrying():
    now = [100.0]
    ex = FakeExecutor()
    d = Dispatcher(ex, 2, lambda f, m: None, lambda f, **kw: None,
                   size_of=lambda f: SIZES[f.id], retry_after_s=60, clock=lambda: now[0])
    d.tick(FEEDS, always)                           # b, d
    ex.finish("b", exc=ValueError("not seeded"))
    assert [f.id for f in d.tick(FEEDS, always)] == ["c"]   # b is skipped, c takes the slot
    ex.finish("c")
    now[0] = 159.0
    assert "b" not in [f.id for f in d.tick(FEEDS, needs_until_done(d))]
    ex.finish("d")
    now[0] = 161.0
    assert [f.id for f in d.tick(FEEDS, needs_until_done(d))][0] == "b"   # due again, and largest


def test_feeds_that_need_no_run_are_skipped_and_sizeless_ones_go_last():
    ex = FakeExecutor()
    d = Dispatcher(ex, 5, lambda f, m: None, lambda f, **kw: None,
                   size_of=lambda f: {"x": 0, "y": 5}.get(f.id, 0))
    feeds = [feed("x"), feed("y"), feed("z")]
    d.tick(feeds, needs_run=lambda f: f.id != "z")
    assert [fid for fid, _ in ex.submitted] == ["y", "x"]


def test_a_needs_run_error_is_recorded_and_the_rest_continue(setup):
    d, ex, statuses, _ = setup

    def needs(f):
        if f.id == "b":
            raise OSError("permission denied")
        return True

    d.tick(FEEDS, needs)
    assert [fid for fid, _ in ex.submitted] == ["d", "c"]
    assert statuses == [("b", {"action": "error", "error": "permission denied"})]


def test_drain_waits_for_every_feed_in_flight(setup):
    d, ex, _, _ = setup
    d.tick(FEEDS, always)
    t = threading.Timer(0.05, lambda: (ex.finish("b"), ex.finish("d")))
    t.start()
    d.drain()
    assert d.in_flight == {}
    assert sorted(f.id for f, _, _ in d.finished) == ["b", "d"]


def test_run_all_runs_every_feed_largest_first_with_the_inline_executor():
    order = []
    d = Dispatcher(InlineExecutor(), 1, run_fn=lambda f, m: order.append((f.id, m)) or {"ok": 1},
                   write_status=lambda f, **kw: None, size_of=lambda f: SIZES[f.id])
    done = d.run_all(FEEDS, "adopt", always)
    assert order == [("b", "adopt"), ("d", "adopt"), ("c", "adopt"), ("e", "adopt"), ("a", "adopt")]
    assert all(ok for _, ok, _ in done) and len(done) == 5


def test_run_all_stops_submitting_when_asked():
    calls = []
    d = Dispatcher(InlineExecutor(), 1, run_fn=lambda f, m: calls.append(f.id),
                   write_status=lambda f, **kw: None, size_of=lambda f: SIZES[f.id])
    d.run_all(FEEDS, "process", always, should_continue=lambda: len(calls) < 2)
    assert calls == ["b", "d"]
