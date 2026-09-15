"""Tests for the pure poll helpers: commit-boundary trimming and replica message shape."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timezone  # noqa: E402

from poll import (  # noqa: E402
    COMMIT_TS_COLUMN,
    build_replica_message,
    commit_ts_iso,
    serialize,
    trim_partial_commit,
)


def _row(commit: int, intent: int, **cols):
    return {
        "IBMSNAP_COMMITSEQ": commit.to_bytes(10, "big"),
        "IBMSNAP_INTENTSEQ": intent.to_bytes(10, "big"),
        "IBMSNAP_OPERATION": cols.pop("op", "U"),
        **cols,
    }


# --- trim_partial_commit -------------------------------------------------


def test_fewer_than_limit_is_complete_and_untouched():
    rows = [_row(1, 1), _row(1, 2), _row(2, 1)]
    kept, cut = trim_partial_commit(rows, limit=10)
    assert kept == rows
    assert cut is None


def test_exactly_limit_drops_trailing_commit():
    rows = [_row(1, 1), _row(1, 2), _row(2, 1), _row(2, 2), _row(3, 1)]
    kept, cut = trim_partial_commit(rows, limit=5)
    assert [r["IBMSNAP_COMMITSEQ"] for r in kept] == [r["IBMSNAP_COMMITSEQ"] for r in rows[:4]]
    assert cut == (3).to_bytes(10, "big")


def test_exactly_limit_drops_whole_trailing_commit_not_just_last_row():
    # commit 2 has three rows and is the one cut off; all three must go
    rows = [_row(1, 1), _row(2, 1), _row(2, 2), _row(2, 3)]
    kept, cut = trim_partial_commit(rows, limit=4)
    assert len(kept) == 1
    assert kept[0]["IBMSNAP_COMMITSEQ"] == (1).to_bytes(10, "big")
    assert cut == (2).to_bytes(10, "big")


def test_single_commit_larger_than_limit_yields_empty_and_its_commitseq():
    rows = [_row(7, i) for i in range(1, 6)]
    kept, cut = trim_partial_commit(rows, limit=5)
    assert kept == []
    assert cut == (7).to_bytes(10, "big")


def test_empty_input():
    assert trim_partial_commit([], limit=5) == ([], None)


# --- serialize ----------------------------------------------------------------


def test_serialize_bytes_to_hex_and_passthrough_scalars():
    assert serialize(b"\x00\x01") == "0001"
    assert serialize(5) == 5
    assert serialize("x") == "x"
    assert serialize(None) is None
    assert serialize(1.5) == 1.5


# --- build_replica_message ---------------------------------------------


DATA = ["TASK_ID", "STATUS"]
BEFORE = ["XTASK_ID", "XSTATUS"]


def test_insert_uses_after_image_and_hex_sequences():
    row = _row(0x1F2C, 0x1F30, op="I", TASK_ID=1, STATUS="A", XTASK_ID=None, XSTATUS=None)
    msg = build_replica_message("feed1", "CSNX", "SCWT_TASK", DATA, BEFORE, row, "I", "2026-09-12T00:00:00.000Z")
    assert msg["feed_id"] == "feed1"
    assert msg["schema"] == "CSNX" and msg["table"] == "SCWT_TASK"
    assert msg["op"] == "I"
    assert msg["row"] == {"TASK_ID": 1, "STATUS": "A"}
    assert len(msg["commitseq"]) == 20 and len(msg["intentseq"]) == 20
    assert int(msg["commitseq"], 16) == 0x1F2C


def test_delete_uses_before_image_when_registration_keeps_one():
    row = _row(1, 1, op="D", TASK_ID=1, STATUS="C", XTASK_ID=1, XSTATUS="A")
    msg = build_replica_message("f", "CSNX", "SCWT_TASK", DATA, BEFORE, row, "D", "t")
    assert msg["row"] == {"TASK_ID": 1, "STATUS": "A"}


def test_delete_falls_back_to_row_columns_without_before_image():
    row = _row(1, 1, op="D", TASK_ID=1, STATUS="C")
    msg = build_replica_message("f", "CSNX", "SCWT_TASK", DATA, [], row, "D", "t")
    assert msg["row"] == {"TASK_ID": 1, "STATUS": "C"}


def test_update_uses_after_image_even_with_before_columns_present():
    row = _row(1, 1, op="U", TASK_ID=1, STATUS="C", XTASK_ID=1, XSTATUS="A")
    msg = build_replica_message("f", "CSNX", "SCWT_TASK", DATA, BEFORE, row, "U", "t")
    assert msg["row"]["STATUS"] == "C"


# --- commit_ts_iso -------------------------------------------------------


def test_commit_time_comes_from_the_uow_join():
    row = _row(1, 1, **{COMMIT_TS_COLUMN: datetime(2026, 9, 13, 17, 50, 7, 123456)})
    assert commit_ts_iso(row, "fallback") == "2026-09-13T17:50:07.123Z"


def test_commit_time_accepts_an_aware_timestamp():
    row = _row(1, 1, **{COMMIT_TS_COLUMN: datetime(2026, 9, 13, 17, 50, 7, tzinfo=timezone.utc)})
    assert commit_ts_iso(row, "fallback") == "2026-09-13T17:50:07.000Z"


def test_commit_time_accepts_a_driver_string():
    row = _row(1, 1, **{COMMIT_TS_COLUMN: "2026-09-13 17:50:07.123456"})
    assert commit_ts_iso(row, "fallback") == "2026-09-13T17:50:07.123Z"
    row = _row(1, 1, **{COMMIT_TS_COLUMN: "2026-09-13 17:50:07"})
    assert commit_ts_iso(row, "fallback") == "2026-09-13T17:50:07Z"


def test_pruned_uow_row_falls_back_to_poll_time():
    """Capture prunes IBMSNAP_UOW on the CD tables' retention; a miss must cost the
    timestamp, not the change."""
    assert commit_ts_iso(_row(1, 1), "2026-09-12T00:00:00.000Z") == "2026-09-12T00:00:00.000Z"


def test_replica_message_carries_both_timestamps():
    row = _row(1, 1, op="I", TASK_ID=1, STATUS="A",
               **{COMMIT_TS_COLUMN: datetime(2026, 9, 13, 17, 50, 7)})
    msg = build_replica_message("f", "CSNX", "SCWT_TASK", DATA, BEFORE, row, "I",
                                "2026-09-13T17:50:31.000Z")
    assert msg["commit_ts"] == "2026-09-13T17:50:07.000Z"
    assert msg["captured_at"] == "2026-09-13T17:50:31.000Z"
