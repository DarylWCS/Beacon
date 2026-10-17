"""Audit-sourced feeds: the start-of-window derivation, the replay rules, the versions,
the watermark and the reconcile (audit.py, CsvFeedService.audit_load)."""

import json
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import audit  # noqa: E402
from audit import AuditSpec  # noqa: E402
from config import Config  # noqa: E402
from feeds import CsvFeed, parse_feeds  # noqa: E402
from reader import CSVReadError  # noqa: E402
from sequence import CSV_BAND  # noqa: E402
from service import CsvFeedService  # noqa: E402
from tests.test_service import FakeLoader, FakeRedis  # noqa: E402

COLS = ("CPY_CD", "FACL", "PALLET_SEQ", "LOC", "QTY")
PK = ("CPY_CD", "FACL", "PALLET_SEQ")
AUDIT_HEAD = ",".join(COLS + ("AUDIT_ACTION", "AUDIT_DATE", "AUDIT_TIME", "AUDIT_USER", "AUDIT_ID"))
SNAP_HEAD = ",".join(COLS)


def a(seq, loc, qty, action, date, time, aid, facl="1"):
    return f'"CLICK","{facl}",{seq},"{loc}",{qty},"{action}","{date}","{time}","U1",{aid}'


# 6 Oct-ish story, out of AUDIT_ID order on purpose:
#   pallet 1: existed at T0 at A1 (its first row is a UB), moved to B2, then C3
#   pallet 2: inserted in the window, then deleted
#   pallet 3: existed at T0, deleted (first row a D)
#   pallet 4: existed at T0, pushed: a UB with nothing after it
#   pallet 5: never touched: comes from the snapshot only
AUDIT = "\n".join([AUDIT_HEAD,
    a(1, "B2      ", 10, "UA", "2026-10-06", "08:00:00", 102),
    a(1, "A1      ", 10, "UB", "2026-10-06", "08:00:00", 101),
    a(2, "Z9", 5, "I", "2026-10-06", "09:00:00", 110),
    a(1, "C3", 7, "UA", "2026-10-07", "10:00:00", 121),
    a(1, "B2      ", 10, "UB", "2026-10-07", "10:00:00", 120),
    a(3, "D4", 3, "D", "2026-10-06", "11:00:00", 130),
    a(2, "Z9", 5, "D", "2026-10-07", "12:00:00", 140),
    a(4, "E5", 2, "UB", "2026-10-07", "13:00:00", 150),
]) + "\n"
# The snapshot, taken 7 Oct 09:30 Johannesburg: pallet 1 at B2 (its 10:00 move is
# later), pallet 2 present (deleted at 12:00), pallet 3 already gone, 4 and 5 present.
SNAPSHOT = "\n".join([SNAP_HEAD,
    '"CLICK","1",1,"B2      ",10', '"CLICK","1",2,"Z9",5', '"CLICK","1",4,"E5",2', '"CLICK","1",5,"F6",1',
]) + "\n"
SPEC = AuditSpec(file="SCWA_P.csv")


def events(path, after_id=0, trim=True):
    return list(audit.read_events(str(path), SPEC, COLS, trim=trim, after_id=after_id))


@pytest.fixture
def files(tmp_path):
    drop = tmp_path / "drop"
    drop.mkdir()
    (drop / "SCWA_P.csv").write_text(AUDIT, encoding="utf-8")
    (drop / "SCWT_P.csv").write_text(SNAPSHOT, encoding="utf-8")
    return drop


# -- reading ---------------------------------------------------------------------------


def test_audit_time_is_johannesburg_wall_clock_stored_in_utc(files):
    e = events(files / "SCWA_P.csv")[0]
    assert e.ts == datetime(2026, 10, 6, 6, 0, tzinfo=timezone.utc)
    assert e.row["LOC"] == "B2"                     # trimmed
    assert set(e.row) == set(COLS)                  # projected: no AUDIT_* columns


def test_the_watermark_skips_rows_already_loaded(files):
    assert [e.aid for e in events(files / "SCWA_P.csv", after_id=121)] == [130, 140, 150]


def test_unknown_actions_and_bad_times_are_refused(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text(AUDIT_HEAD + "\n" + a(1, "A", 1, "X", "2026-10-06", "08:00:00", 1) + "\n", encoding="utf-8")
    with pytest.raises(CSVReadError, match="unknown AUDIT_ACTION"):
        events(p)
    p.write_text(AUDIT_HEAD + "\n" + a(1, "A", 1, "I", "06/10/2026", "08:00:00", 1) + "\n", encoding="utf-8")
    with pytest.raises(CSVReadError, match="bad AUDIT_DATE"):
        events(p)


# -- the rules ----------------------------------------------------------------------------


def test_start_of_window_from_earliest_rows_and_the_snapshot(files):
    tracks, first_ts, max_aid = audit.summarize(events(files / "SCWA_P.csv"), PK)
    assert max_aid == 150
    assert audit.window_start(first_ts) == datetime(2026, 10, 6, 5, 59, 59, tzinfo=timezone.utc)
    from reader import read_rows
    seed = dict(audit.start_state(tracks, (audit.trim_row(r) for r in read_rows(str(files / "SCWT_P.csv"), COLS)), PK))
    assert set(seed) == {("CLICK", "1", "1"), ("CLICK", "1", "3"), ("CLICK", "1", "4"), ("CLICK", "1", "5")}
    assert seed[("CLICK", "1", "1")]["LOC"] == "A1"     # its earliest before-image, not the snapshot
    assert seed[("CLICK", "1", "3")]["LOC"] == "D4"     # the D's image: it existed at T0
    assert seed[("CLICK", "1", "5")]["LOC"] == "F6"     # untouched: from the snapshot
    assert ("CLICK", "1", "2") not in seed              # inserted in the window


def test_changes_publish_i_ua_d_and_a_ub_only_when_nothing_follows(files):
    evs = events(files / "SCWA_P.csv")
    tracks, _, _ = audit.summarize(evs, PK)
    chs = {(c.row["PALLET_SEQ"], c.op, c.row["LOC"]) for c in audit.changes(evs, tracks, PK)}
    assert chs == {("1", "U", "B2"), ("1", "U", "C3"), ("2", "I", "Z9"), ("2", "D", "Z9"),
                   ("3", "D", "D4"), ("4", "D", "E5")}


def test_versions_rise_with_time_and_id_and_seed_comes_first():
    t = datetime(2026, 10, 6, 6, 0, tzinfo=timezone.utc)
    same_second = [audit.audit_commitseq(t, 101), audit.audit_commitseq(t, 102)]
    assert same_second[0] < same_second[1]                           # UB/UA in one second
    assert audit.audit_commitseq(t, 999_999) < audit.audit_commitseq(t.replace(second=1), 5)
    assert audit.audit_commitseq(t, 0) < same_second[0]               # the T0 seed sorts first
    assert all(v >= CSV_BAND for v in same_second)                    # still in the CSV band
    with pytest.raises(ValueError):
        audit.audit_commitseq(t, 1 << 40)


# -- reconcile ------------------------------------------------------------------------------


def snapshot_hashes(path):
    from reader import read_rows
    return {audit.key_of(r, PK): audit.row_hash(r) for r in (audit.trim_row(r) for r in read_rows(str(path), COLS))}


def test_reconcile_matches_at_the_extract_time_and_finds_it(files):
    tls = audit.timelines(events(files / "SCWA_P.csv"), PK)
    snap = snapshot_hashes(files / "SCWT_P.csv")
    at = datetime(2026, 10, 7, 7, 30, tzinfo=timezone.utc)            # 09:30 Johannesburg
    r = audit.reconcile(tls, snap, at)
    assert r.differences == 0 and r.matched == 4                      # pallets 1-4 (5 has no rows)
    late = audit.reconcile(tls, snap, datetime(2026, 10, 7, 11, 30, tzinfo=timezone.utc))
    assert late.differences == 3                                      # 1 moved, 2 and 4 gone by then
    assert late.missing == [("CLICK", "1", "2"), ("CLICK", "1", "4")]
    cands = [datetime(2026, 10, 7, h, 0, tzinfo=timezone.utc) for h in range(0, 24)]
    assert audit.best_reconcile(tls, snap, cands).differences == 0


def test_reconcile_names_what_is_missing_extra_or_different(files):
    tls = audit.timelines(events(files / "SCWA_P.csv"), PK)
    snap = snapshot_hashes(files / "SCWT_P.csv")
    snap.pop(("CLICK", "1", "2"))                                     # the snapshot lacks pallet 2
    snap[("CLICK", "1", "1")] = b"x"                                  # and disagrees on pallet 1
    r = audit.reconcile(tls, snap, datetime(2026, 10, 7, 7, 30, tzinfo=timezone.utc))
    assert r.extra == [("CLICK", "1", "2")] and r.different == [("CLICK", "1", "1")]


def test_reconcile_only_compares_facilities_the_snapshot_holds(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text(AUDIT_HEAD + "\n" + a(9, "X", 1, "I", "2026-10-06", "08:00:00", 1, facl="3") + "\n", encoding="utf-8")
    tls = audit.timelines(events(p), PK)
    r = audit.reconcile(tls, {}, datetime(2026, 10, 7, tzinfo=timezone.utc), covered={"1"}, facility_of=lambda k: k[1])
    assert r.compared == 0


# -- the service ------------------------------------------------------------------------------


@pytest.fixture
def svc(files, tmp_path, monkeypatch):
    state, work = tmp_path / "state", tmp_path / "work"
    state.mkdir()
    work.mkdir()
    monkeypatch.setenv("CSV_ROOT", str(files))
    monkeypatch.setenv("CSV_STATE_DIR", str(state))
    monkeypatch.setenv("CSV_WORK_DIR", str(work))
    feed = CsvFeed(id="p1", name="P", source_schema="CSNX", source_table="SCWT_PALLET", file="SCWT_P.csv",
                   delimiter=",", encoding="utf-8-sig", null_token="", business_date_from="mtime",
                   primary_key_columns=PK, source_columns=COLS, keep_missing=False, trim_char=True, audit=SPEC)
    r = FakeRedis()
    return CsvFeedService(Config(), r, FakeLoader({"p1": feed})), feed, r, files


def msgs(r):
    return [json.loads(e["data"]) for e in r.entries]


def test_first_load_seeds_then_replays_and_records_the_watermark(svc):
    service, feed, r, _ = svc
    assert service._needs_run(feed)
    out = service.process(feed)                                       # routed to the audit load
    assert out == {"status": "success", "seeded": 4, "published": 6, "last_audit_id": 150}
    m = msgs(r)
    seeds, changes = m[:4], m[4:]
    assert {s["op"] for s in seeds} == {"I"} and {s["commit_ts"] for s in seeds} == {"2026-10-06T05:59:59.000Z"}
    assert all(int(c["commitseq"], 16) > int(seeds[0]["commitseq"], 16) for c in changes)
    assert changes[0]["row"]["LOC"] == "B2" and changes[0]["commit_ts"] == "2026-10-06T06:00:00.000Z"
    state = json.loads(open(service._audit_state_path(feed)).read())
    assert state["last_audit_id"] == 150 and state["pulls"][0]["seeded"] == 4
    assert not service._needs_run(feed)                               # loaded: nothing new


def test_a_later_pull_continues_from_the_watermark_without_reseeding(svc):
    service, feed, r, files = svc
    service.process(feed)
    r.entries.clear()
    # The next pull overlaps the last one (AUDIT_ID 140, 150 again) and adds 160.
    (files / "SCWA_P.csv").write_text("\n".join([AUDIT_HEAD,
        a(2, "Z9", 5, "D", "2026-10-07", "12:00:00", 140),
        a(4, "E5", 2, "UB", "2026-10-07", "13:00:00", 150),
        a(6, "G7", 4, "I", "2026-10-08", "07:00:00", 160)]) + "\n", encoding="utf-8")
    os.utime(files / "SCWA_P.csv", (2e9, 2e9))
    assert service._needs_run(feed)
    out = service.process(feed)
    assert out["seeded"] == 0 and out["published"] == 1 and out["last_audit_id"] == 160
    assert msgs(r)[0]["op"] == "I" and msgs(r)[0]["row"]["PALLET_SEQ"] == "6"


def test_the_first_load_needs_the_snapshot(svc):
    service, feed, r, files = svc
    os.remove(files / "SCWT_P.csv")
    with pytest.raises(CSVReadError, match="needs the snapshot"):
        service.process(feed)
    assert r.entries == []


def test_service_reconcile_searches_for_the_extract_time(svc):
    service, feed, _, files = svc
    os.utime(files / "SCWT_P.csv", (datetime(2026, 10, 7, 8, 0, tzinfo=timezone.utc).timestamp(),) * 2)
    r = service.audit_reconcile(feed)                                 # tries every 5 min within 12 h
    assert r.differences == 0
    # Nothing changed between 6 Oct 09:00 UTC (pallet 3 gone) and 7 Oct 08:00 UTC
    # (pallet 1 moves): every candidate in it is as good, and the window says so.
    lo, hi = r.window
    assert lo <= datetime(2026, 10, 7, 7, 30, tzinfo=timezone.utc) <= hi
    assert hi <= datetime(2026, 10, 7, 8, 0, tzinfo=timezone.utc)
    assert "best between" in r.summary()


def test_feed_config_parses_audit_and_trim():
    item = {"id": "p1", "name": "P", "source_type": "csv", "primary_key_columns": ["cpy_cd"],
            "columns": [{"source_column": "CPY_CD", "target_column": "cpy_cd", "ordinal": 0}],
            "source_config": {"file": "SCWT_P.csv", "trim_char": True,
                              "audit": {"file": "SCWA_P.csv", "timezone": "Africa/Johannesburg"}}}
    f = parse_feeds([item])["p1"]
    assert f.trim_char and f.audit == AuditSpec(file="SCWA_P.csv")
    bad = {**item, "source_config": {"file": "x.csv", "audit": {"timezone": "UTC"}}}
    assert parse_feeds([bad]) == {}
