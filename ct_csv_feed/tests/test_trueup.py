"""Truing up an audit-sourced feed against a full snapshot (trueup.py, spec D16)."""

import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import trueup  # noqa: E402
from audit import audit_commitseq  # noqa: E402
from trueup import KeyState  # noqa: E402

UTC = timezone.utc
JNB = ZoneInfo("Africa/Johannesburg")
T0 = datetime(2026, 10, 5, 22, 0, tzinfo=UTC)
AT = datetime(2026, 10, 19, 18, 6, 36, tzinfo=UTC)


def row(seq, serial=1, maint=("2026-10-01", "08:00:00"), created=("2026-10-01", "07:00:00")):
    return {"PALLET_SEQ": str(seq), "UPDATE_SERIAL": str(serial), "MAINT_DATE": maint[0],
            "MAINT_TIME": maint[1], "CREATE_DATE": created[0], "CREATE_TIME": created[1]}


def ts(r, d, t):
    return trueup.local_ts(r.get(d), r.get(t), JNB)


def run(replica, snapshot, gone=None):
    return list(trueup.plan(
        replica, snapshot, t0=T0, at=AT,
        created_at=lambda k, r: ts(r, "CREATE_DATE", "CREATE_TIME"),
        gone_at=lambda k: (gone or {}).get(k),
        maint_at=lambda r: ts(r, "MAINT_DATE", "MAINT_TIME")))


def state(r, last, alive=True, seed=False, first_change=None):
    return KeyState(alive=alive, last_ts=last, serial=trueup.serial_of(r), row=r,
                    seed_row=r if seed else None, first_change_ts=first_change)


def test_local_ts_is_johannesburg():
    assert trueup.local_ts("2026-10-15", "20:34:58", JNB) == datetime(2026, 10, 15, 18, 34, 58, tzinfo=UTC)
    assert trueup.local_ts("", "20:34:58", JNB) is None


def test_norm_reads_csv_and_clickhouse_alike():
    assert trueup.serial_of({"UPDATE_SERIAL": "12", "MAINT_DATE": "2026-10-01", "MAINT_TIME": "08:00:00"}) == \
        trueup.serial_of({"UPDATE_SERIAL": 12, "MAINT_DATE": "2026-10-01", "MAINT_TIME": "08:00:00 "})


def test_matching_key_needs_nothing():
    r = row(1)
    assert run({("1",): state(r, T0, seed=True)}, {("1",): r}) == []


def test_old_key_missing_from_the_replica_is_inserted_at_t0():
    r = row(2)
    [c] = run({}, {("2",): r})
    assert (c.op, c.ts, c.commitseq) == ("I", T0, audit_commitseq(T0, 0))


def test_new_key_missing_from_the_replica_is_inserted_at_its_creation():
    r = row(3, created=("2026-10-12", "10:00:00"))
    [c] = run({}, {("3",): r})
    assert (c.op, c.ts) == ("I", datetime(2026, 10, 12, 8, 0, tzinfo=UTC))


def test_seed_created_after_t0_is_retracted_then_despatched():
    # Built at picking on 15 Oct, despatched that evening: no audit row either way.
    r = row(4, created=("2026-10-15", "13:00:00"), maint=("2026-10-15", "13:00:00"))
    shipped = datetime(2026, 10, 15, 17, 0, tzinfo=UTC)
    cs = run({("4",): state(r, T0, seed=True)}, {}, gone={("4",): shipped})
    assert [(c.op, c.ts) for c in cs] == [
        ("D", T0), ("I", datetime(2026, 10, 15, 11, 0, tzinfo=UTC)), ("D", shipped)]
    assert cs[0].commitseq == audit_commitseq(T0, trueup.RETRACT_ID)
    assert audit_commitseq(T0, 0) < cs[0].commitseq < cs[1].commitseq < cs[2].commitseq


def test_seed_with_later_changes_is_reinserted_before_the_first_change():
    r = row(5, created=("2026-10-15", "13:00:00"))
    first = datetime(2026, 10, 15, 10, 0, tzinfo=UTC)
    cs = run({("5",): state(r, first + timedelta(hours=2), seed=True, first_change=first)}, {("5",): r})
    assert [(c.op, c.ts) for c in cs] == [("D", T0), ("I", first - timedelta(seconds=1))]


def test_gone_without_despatch_time_is_deleted_at_the_extract():
    r = row(6)
    [c] = run({("6",): state(r, datetime(2026, 10, 16, tzinfo=UTC))}, {})
    assert (c.op, c.ts) == ("D", AT)


def test_a_correction_is_never_older_than_the_latest_version():
    r = row(7)
    last = datetime(2026, 10, 16, 9, 0, tzinfo=UTC)
    [c] = run({("7",): state(r, last)}, {}, gone={("7",): last - timedelta(days=1)})
    assert c.ts == last + timedelta(seconds=1)


def test_changed_outside_the_pull_is_updated_at_its_maint_time():
    old, new = row(8, serial=1), row(8, serial=2, maint=("2026-10-17", "21:00:00"))
    [c] = run({("8",): state(old, datetime(2026, 10, 17, 18, 0, tzinfo=UTC))}, {("8",): new})
    assert (c.op, c.row, c.ts) == ("U", new, datetime(2026, 10, 17, 19, 0, tzinfo=UTC))


def test_deleted_in_the_replica_but_in_the_snapshot_comes_back():
    r = row(9, maint=("2026-10-19", "20:00:00"))
    [c] = run({("9",): state(r, datetime(2026, 10, 19, 17, 0, tzinfo=UTC), alive=False)}, {("9",): r})
    assert (c.op, c.ts) == ("I", datetime(2026, 10, 19, 18, 0, tzinfo=UTC))


def test_a_retracted_seed_is_not_retracted_again():
    r = row(10, created=("2026-10-15", "13:00:00"))
    st = state(r, datetime(2026, 10, 15, 11, 0, tzinfo=UTC), seed=True)
    st.retracted = True
    assert run({("10",): st}, {("10",): r}) == []
