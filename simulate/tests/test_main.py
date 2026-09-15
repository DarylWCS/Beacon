"""Tests for the CLI orchestrator (no real Redis; injected fake + fixed now)."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
from datetime import datetime, timezone
from types import SimpleNamespace

from main import build_all_events, run
from mapping import SimMapping, TableMapping


class FakeRedis:
    def __init__(self):
        self.adds = []

    def xadd(self, stream, fields):
        self.adds.append((stream, fields))
        return b"1-1"


def _mapping():
    return SimMapping(tables=[TableMapping(
        name="scwt_task", file="SCWT_TASK.csv", event_type="task_completed",
        source="csnx.scwt_task", timestamp_column="COMPLETE_DATE",
        event_id_keys=["TASK_ID"],
        fields={"task_id": "TASK_ID", "complete_date": "COMPLETE_DATE"},
        row_filter=None,
    )])


def _write_csv(d):
    p = os.path.join(d, "SCWT_TASK.csv")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("TASK_ID,COMPLETE_DATE\n1,2026-01-02\n2,2026-01-01\n")
    return p


def test_build_all_events_reads_and_builds(tmp_path):
    _write_csv(str(tmp_path))
    events = build_all_events(_mapping(), str(tmp_path))
    assert len(events) == 2
    assert {e["data"]["task_id"] for e in events} == {"1", "2"}


def test_build_all_events_missing_file_skipped(tmp_path):
    events = build_all_events(_mapping(), str(tmp_path))   # no file written
    assert events == []


def test_build_all_events_limit(tmp_path):
    _write_csv(str(tmp_path))
    events = build_all_events(_mapping(), str(tmp_path), limit=1)
    assert len(events) == 1


def test_run_bulk_emits_in_timestamp_order(tmp_path, monkeypatch):
    _write_csv(str(tmp_path))
    fake = FakeRedis()
    monkeypatch.setattr("main.load_mapping", lambda _p: _mapping())
    args = SimpleNamespace(
        mapping="ignored", exports=str(tmp_path), mode="bulk", speed=1.0,
        shift_to_now=False, stream="ct.events", limit=None, dry_run=False,
    )
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    count = run(args, fake, now)
    assert count == 2
    # earliest timestamp (task 2 @ 2026-01-01) emitted first
    first = json.loads(fake.adds[0][1]["data"])
    assert first["data"]["task_id"] == "2"


def test_run_shift_to_now_moves_latest_to_now(tmp_path, monkeypatch):
    _write_csv(str(tmp_path))
    fake = FakeRedis()
    monkeypatch.setattr("main.load_mapping", lambda _p: _mapping())
    args = SimpleNamespace(
        mapping="ignored", exports=str(tmp_path), mode="bulk", speed=1.0,
        shift_to_now=True, stream="ct.events", limit=None, dry_run=False,
    )
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    run(args, fake, now)
    # latest source row (task 1 @ 2026-01-02) should now be exactly `now`
    stamps = sorted(json.loads(a[1]["data"])["timestamp"] for a in fake.adds)
    assert stamps[-1] == "2026-06-27T00:00:00.000000Z"


def test_run_dry_run_emits_nothing(tmp_path, monkeypatch):
    _write_csv(str(tmp_path))
    fake = FakeRedis()
    monkeypatch.setattr("main.load_mapping", lambda _p: _mapping())
    args = SimpleNamespace(
        mapping="ignored", exports=str(tmp_path), mode="bulk", speed=1.0,
        shift_to_now=False, stream="ct.events", limit=None, dry_run=True,
    )
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    count = run(args, fake, now)
    assert count == 2
    assert fake.adds == []
