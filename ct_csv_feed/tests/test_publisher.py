"""Envelope construction and publish pacing.

The envelope test imports ct_replica_writer's real decoder rather than restating the
field list. A copy would drift: the point is that what this service writes is byte-for-
byte something the deployed writers accept.
"""

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from diff import Change  # noqa: E402
from publisher import LoadStamp, Publisher, build_message, iso_z, messages  # noqa: E402
from sequence import CSV_BAND  # noqa: E402

BUSINESS_DATE = datetime(2026, 9, 29, tzinfo=timezone.utc)
LOAD_TIME = datetime(2026, 9, 30, 2, 15, 0, tzinfo=timezone.utc)
STAMP = LoadStamp.for_load(BUSINESS_DATE, LOAD_TIME)


def change(op="U", key=("1",), row=None):
    return Change(op, key, row if row is not None else {"TASK_ID": "1", "STATUS": "C"})


# -- the real decoder, loaded from the sibling service ---------------------------------


def _load_replica_decode():
    """Import ct_replica_writer/message.py directly.

    It imports `loader` for a type annotation only, so a stub satisfies it without
    dragging in requests. Skips rather than fails if the sibling service is not present,
    so this suite still runs from a copy of ct_csv_feed alone.
    """
    root = os.path.dirname(os.path.dirname(HERE))
    path = os.path.join(root, "ct_replica_writer", "message.py")
    if not os.path.exists(path):
        pytest.skip("ct_replica_writer not present")
    if "loader" not in sys.modules:
        import types
        stub = types.ModuleType("loader")
        stub.Feed = object
        sys.modules["loader"] = stub
    spec = importlib.util.spec_from_file_location("replica_message", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_envelope_is_accepted_by_the_replica_writers_decoder():
    mod = _load_replica_decode()
    msg = build_message("feed-1", "CSV", "SCWT_TASK", change(), 7, STAMP)

    decoded = mod.decode({"data": json.dumps(msg)})

    assert decoded is not None, "the replica writer would DLQ this message"
    assert decoded.feed_id == "feed-1"
    assert decoded.op == "U"
    assert decoded.commitseq == STAMP.commitseq
    assert decoded.intentseq == 7
    assert decoded.commit_ts == BUSINESS_DATE
    assert decoded.captured_at == LOAD_TIME
    assert decoded.row == {"TASK_ID": "1", "STATUS": "C"}


@pytest.mark.parametrize("op", ["I", "U", "D"])
def test_every_op_survives_the_decoder(op):
    mod = _load_replica_decode()
    msg = build_message("f", "CSV", "T", change(op=op), 0, STAMP)
    assert mod.decode({"data": json.dumps(msg)}).op == op


# -- stamping ---


def test_commit_ts_is_the_business_date_not_the_load_time():
    """<t>_raw partitions and expires by toYYYYMM(_commit_ts). Using the load time would
    pile every night's delta into the current month."""
    assert STAMP.commit_ts == BUSINESS_DATE
    assert STAMP.captured_at == LOAD_TIME
    assert STAMP.commit_ts != STAMP.captured_at


def test_commitseq_is_in_the_csv_band():
    assert STAMP.commitseq >= CSV_BAND


def test_one_commitseq_for_the_whole_load_with_ordinals_in_intentseq():
    msgs = list(messages("f", "CSV", "T", [change(), change(), change()], STAMP))
    assert len({m["commitseq"] for m in msgs}) == 1
    assert [int(m["intentseq"], 16) for m in msgs] == [0, 1, 2]


def test_row_carries_source_column_names():
    """The writers apply the feed's mapping, so the envelope must not pre-map."""
    msg = build_message("f", "CSV", "T", change(row={"TASK_ID": "9"}), 0, STAMP)
    assert msg["row"] == {"TASK_ID": "9"}


def test_iso_z_format_matches_the_pollers():
    assert iso_z(datetime(2026, 9, 29, 14, 3, 11, 412000, tzinfo=timezone.utc)) == "2026-09-29T14:03:11.412Z"


def test_naive_timestamp_is_treated_as_utc():
    assert iso_z(datetime(2026, 9, 29, 1, 2, 3)) == "2026-09-29T01:02:03.000Z"


# -- publishing ---


class FakeRedis:
    def __init__(self, lengths=None):
        self.added = []
        self._lengths = list(lengths or [0])
        self.xlen_calls = 0

    def pipeline(self, transaction=False):
        return FakePipeline(self)

    def xlen(self, stream):
        self.xlen_calls += 1
        return self._lengths[min(self.xlen_calls - 1, len(self._lengths) - 1)]

    def xinfo_groups(self, stream):
        # One consumer group whose unread lag is the scripted "length"; the publisher
        # must throttle on this, not on XLEN, which never falls once entries are consumed.
        return [{"name": "replica-raw", "pending": 0, "lag": self.xlen(stream)}]


class FakePipeline:
    def __init__(self, parent):
        self._parent = parent
        self._buf = []

    def xadd(self, stream, fields, maxlen=None, approximate=None):
        self._buf.append((stream, fields, maxlen))

    def execute(self):
        self._parent.added.extend(self._buf)
        self._buf = []


class Cfg:
    replica_stream = "ct.replica"
    replica_stream_maxlen = 5_000_000
    publish_chunk_rows = 2
    stream_high_water = 2_000_000
    backpressure_poll_s = 0.0


def test_publishes_every_message_in_order():
    r = FakeRedis()
    msgs = list(messages("f", "CSV", "T", [change(key=(str(i),)) for i in range(5)], STAMP))
    assert Publisher(r, Cfg()).publish(msgs) == 5
    ordinals = [int(json.loads(f["data"])["intentseq"], 16) for _, f, _ in r.added]
    assert ordinals == [0, 1, 2, 3, 4]


def test_chunks_are_flushed_as_they_fill():
    r = FakeRedis()
    Publisher(r, Cfg()).publish(list(messages("f", "CSV", "T", [change()] * 5, STAMP)))
    assert len(r.added) == 5          # 2 + 2 + 1, all landed


def test_maxlen_is_applied_to_every_add():
    r = FakeRedis()
    Publisher(r, Cfg()).publish(list(messages("f", "CSV", "T", [change()], STAMP)))
    assert all(maxlen == 5_000_000 for _, _, maxlen in r.added)


def test_backpressure_waits_until_the_stream_drains():
    """Above the high-water mark the publisher must stall rather than push the stream
    toward MAXLEN, where it would trim entries nobody has consumed."""
    r = FakeRedis(lengths=[3_000_000, 3_000_000, 10])
    assert Publisher(r, Cfg()).publish(list(messages("f", "CSV", "T", [change()] * 4, STAMP))) == 4
    assert r.xlen_calls >= 3          # it looked again rather than charging on


def test_stops_when_asked_to():
    r = FakeRedis()
    msgs = messages("f", "CSV", "T", (change() for _ in range(100)), STAMP)
    sent = Publisher(r, Cfg()).publish(msgs, should_continue=lambda: len(r.added) < 4)
    assert sent < 100


def test_final_stamp_is_in_the_final_band():
    from sequence import FINAL_BAND
    final = LoadStamp.for_load(BUSINESS_DATE, LOAD_TIME, final=True)
    assert final.commitseq >= FINAL_BAND
    assert STAMP.commitseq < FINAL_BAND
    assert final.commit_ts == STAMP.commit_ts and final.captured_at == STAMP.captured_at
