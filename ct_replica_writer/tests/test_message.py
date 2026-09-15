"""Stream entry decoding and source->target mapping."""

import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from loader import Column, Feed  # noqa: E402
from message import ch_datetime, decode, map_row  # noqa: E402


def _payload(**over):
    m = {
        "feed_id": "f1", "schema": "CSNX", "table": "SCWT_TASK", "op": "U",
        "commitseq": "00000000000000001f2c", "intentseq": "00000000000000001f30",
        "commit_ts": "2026-09-12T14:03:09.100Z",
        "captured_at": "2026-09-12T14:03:11.412Z",
        "row": {"TASK_ID": 110249212, "STATUS": "C", "QTY": "45.50"},
    }
    m.update(over)
    return {"data": json.dumps(m)}


def test_decode_happy_path():
    r = decode(_payload())
    assert r is not None
    assert r.feed_id == "f1" and r.op == "U"
    assert r.commitseq == 0x1F2C and r.intentseq == 0x1F30
    assert r.captured_at == datetime(2026, 9, 12, 14, 3, 11, 412000, tzinfo=timezone.utc)
    assert r.commit_ts == datetime(2026, 9, 12, 14, 3, 9, 100000, tzinfo=timezone.utc)
    assert r.row["STATUS"] == "C"
    assert r.seq == (0x1F2C, 0x1F30)


def test_decode_without_commit_ts_falls_back_to_capture_time():
    """Entries published before the UOW join, and rows whose UOW record was pruned."""
    m = json.loads(_payload()["data"])
    del m["commit_ts"]
    r = decode({"data": json.dumps(m)})
    assert r.commit_ts == r.captured_at == datetime(2026, 9, 12, 14, 3, 11, 412000, tzinfo=timezone.utc)


def test_decode_rejects_bad_json_missing_keys_and_bad_op():
    assert decode({"data": "{not json"}) is None
    assert decode({}) is None
    assert decode({"data": json.dumps({"feed_id": "f1"})}) is None
    assert decode(_payload(op="X")) is None
    assert decode(_payload(row="not a dict")) is None
    assert decode(_payload(commitseq="zz")) is None


def test_decode_lowercase_op_normalised():
    assert decode(_payload(op="d")).op == "D"


def test_map_row_applies_mapping_and_transform():
    feed = Feed(
        id="f1", name="n", target_schema="db", target_table="t", primary_key_columns=("task_id",),
        keep_history=True, retention_months=None,
        columns=(
            Column("TASK_ID", "task_id", "bigint"),
            Column("STATUS", "status", "text", transform="value.lower()"),
            Column("MISSING", "missing", "text"),
        ),
    )
    r = decode(_payload())
    assert map_row(feed, r) == {"task_id": 110249212, "status": "c", "missing": None}


def test_ch_datetime_format():
    dt = datetime(2026, 9, 12, 14, 3, 11, 412999, tzinfo=timezone.utc)
    assert ch_datetime(dt) == "2026-09-12 14:03:11.412"
