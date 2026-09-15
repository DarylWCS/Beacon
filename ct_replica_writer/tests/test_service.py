"""Writer loop behaviour with fake Redis, sink and loader: classification, DLQ, flush/ack."""

import json
import os
import sys
import types
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.modules.setdefault("clickhouse_connect", types.ModuleType("clickhouse_connect"))

from loader import Column, Feed  # noqa: E402
from service import Writer  # noqa: E402


class _Cfg:
    sink_mode = "current"
    input_stream = "ct.replica"
    dlq_stream = "ct.replica._dlq"
    dlq_maxlen = 1000
    consumer_group = "replica-current"
    consumer_name = "test"
    read_count = 100
    block_ms = 1
    autoclaim_idle_ms = 300000
    table_batch_rows = 3
    flush_interval_s = 1000.0
    max_buffered_rows = 10_000
    refresh_interval_s = 30
    status_key = "ct.replica.status.current"


class _FakeRedis:
    def __init__(self):
        self.acked: list[str] = []
        self.added: list[tuple[str, dict]] = []
        self.hashes: dict[str, dict] = {}

    def xack(self, stream, group, *ids):
        self.acked.extend(ids)

    def xadd(self, stream, fields, **kw):
        self.added.append((stream, fields))

    def hset(self, key, field, value):
        self.hashes.setdefault(key, {})[field] = value


class _FakeSink:
    def __init__(self, fail_first=False):
        self.inserted: list[tuple[str, int]] = []
        self.ensured: list[str] = []
        self.fail_first = fail_first

    def wants(self, feed):
        return True

    def table(self, feed):
        return f"{feed.target_table}_current"

    def ensure(self, feed):
        self.ensured.append(feed.id)

    def insert(self, feed, items):
        if self.fail_first:
            self.fail_first = False
            raise RuntimeError("clickhouse down")
        self.inserted.append((feed.id, len(items)))
        return len(items)


class _FakeLoader:
    """Scripted responses: each refresh() pops the next dict (None = API failure)."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self._current: dict = {}

    def refresh(self):
        self.calls += 1
        if not self.responses:
            return True
        nxt = self.responses.pop(0)
        if nxt is None:
            return False
        self._current = nxt
        return True

    def snapshot(self):
        return dict(self._current)


FEED_A = Feed("a", "a_feed", "db", "a", ("id",), True, None, (Column("ID", "id", "bigint"),))
FEED_B = Feed("b", "b_feed", "db", "b", ("id",), True, None, (Column("ID", "id", "bigint"),))


def _entry(msg_id, feed_id, n):
    return (msg_id, {"data": json.dumps({
        "feed_id": feed_id, "schema": "S", "table": "T", "op": "I",
        "commitseq": f"{n:020x}", "intentseq": f"{1:020x}",
        "captured_at": datetime(2026, 9, 12, tzinfo=timezone.utc).isoformat(),
        "row": {"ID": n},
    })})


def _writer(loader_responses, sink=None):
    r = _FakeRedis()
    sink = sink or _FakeSink()
    w = Writer(_Cfg(), r, sink, _FakeLoader(loader_responses))
    return w, r, sink


def test_startup_refresh_ensures_known_feeds():
    w, r, sink = _writer([{"a": FEED_A}])
    assert w.refresh_feeds(force=True) is True
    assert sink.ensured == ["a"]
    assert w.feeds_loaded


def test_unknown_feed_triggers_forced_refresh_then_buffers():
    # first refresh knows only A; the forced one (triggered by a B row) learns B
    w, r, sink = _writer([{"a": FEED_A}, {"a": FEED_A, "b": FEED_B}])
    w.refresh_feeds(force=True)
    w.ingest([_entry("1-0", "b", 1)])
    assert r.added == []                       # not dead-lettered
    assert w._buffer.size("b") == 1
    assert "b" in sink.ensured
    assert w._loader.calls == 2


def test_still_unknown_after_refresh_goes_to_dlq_with_reason():
    w, r, sink = _writer([{"a": FEED_A}, {"a": FEED_A}])
    w.refresh_feeds(force=True)
    w.ingest([_entry("1-0", "zzz", 1)])
    assert len(r.added) == 1
    stream, fields = r.added[0]
    assert stream == "ct.replica._dlq"
    assert fields["reason"] == "unknown_feed" and fields["source_id"] == "1-0"
    assert r.acked == ["1-0"]


def test_forced_refresh_is_rate_limited():
    w, r, sink = _writer([{"a": FEED_A}, {"a": FEED_A}, {"a": FEED_A}])
    w.refresh_feeds(force=True)
    w.ingest([_entry("1-0", "zzz", 1), _entry("2-0", "zzz", 2)])
    assert w._loader.calls == 2                # one forced refresh for both unknown rows


def test_no_dlq_before_feeds_ever_loaded():
    w, r, sink = _writer([None, None])         # API down twice
    assert w.refresh_feeds(force=True) is False
    w.ingest([_entry("1-0", "a", 1)])
    assert r.added == [] and r.acked == []     # left pending, not dead-lettered
    assert w._buffer.total() == 0


def test_unparseable_entry_goes_to_dlq():
    w, r, sink = _writer([{"a": FEED_A}])
    w.refresh_feeds(force=True)
    w.ingest([("9-0", {"data": "{nope"})])
    assert r.added[0][1]["reason"] == "unparseable"
    assert r.acked == ["9-0"]


def test_flush_inserts_then_acks_and_clears():
    w, r, sink = _writer([{"a": FEED_A}])
    w.refresh_feeds(force=True)
    w.ingest([_entry("1-0", "a", 1), _entry("2-0", "a", 2), _entry("3-0", "a", 3)])
    assert w._buffer.ready() == ["a"]          # size trigger (3)
    w.flush_ready()
    assert sink.inserted == [("a", 3)]
    assert r.acked == ["1-0", "2-0", "3-0"]
    assert w._buffer.total() == 0
    assert "db.a_current" in r.hashes["ct.replica.status.current"]


def test_failed_insert_keeps_rows_and_does_not_ack():
    w, r, sink = _writer([{"a": FEED_A}], sink=_FakeSink(fail_first=True))
    w.refresh_feeds(force=True)
    w.ingest([_entry("1-0", "a", 1), _entry("2-0", "a", 2), _entry("3-0", "a", 3)])
    assert w.flush("a") is False
    assert r.acked == [] and w._buffer.size("a") == 3
    assert w._backoff_until["a"] > 0
    # backoff window blocks an immediate retry
    assert w.flush("a") is False
    w._backoff_until["a"] = 0.0
    assert w.flush("a") is True
    assert r.acked == ["1-0", "2-0", "3-0"]
