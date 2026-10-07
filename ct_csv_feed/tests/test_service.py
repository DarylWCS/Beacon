"""The per-feed flow, wired end to end with a fake Redis.

Covers the ordering the design leans on: the baseline advances only after a successful
publish, so an interrupted or failed run re-diffs the same drop rather than losing it.
"""

import json
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config  # noqa: E402
from feeds import CsvFeed  # noqa: E402
from reader import CSVReadError  # noqa: E402
from sequence import CSV_BAND  # noqa: E402
from service import CsvFeedService, business_date  # noqa: E402

COLUMNS = ("K", "NAME")


class FakeRedis:
    def __init__(self):
        self.entries = []
        self.hashes = {}

    def pipeline(self, transaction=False):
        return FakePipeline(self)

    def xlen(self, stream):
        return len(self.entries)

    def hset(self, key, field, value):
        self.hashes.setdefault(key, {})[field] = value


class FakePipeline:
    def __init__(self, parent):
        self._parent = parent
        self._buf = []

    def xadd(self, stream, fields, maxlen=None, approximate=None):
        self._buf.append(fields)

    def execute(self):
        self._parent.entries.extend(self._buf)
        self._buf = []


class FakeLoader:
    def __init__(self, feeds):
        self._feeds = feeds

    def refresh(self):
        return True

    def snapshot(self):
        return dict(self._feeds)


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "drop"
    state = tmp_path / "state"
    root.mkdir()
    state.mkdir()
    monkeypatch.setenv("CSV_ROOT", str(root))
    monkeypatch.setenv("CSV_STATE_DIR", str(state))
    cfg = Config()
    feed = CsvFeed(
        id="f1", name="T", source_schema="CSV", source_table="t",
        file="T_2026-09-29.csv", delimiter=",", encoding="utf-8-sig",
        null_token="", business_date_from="filename",
        primary_key_columns=("K",), source_columns=COLUMNS,
        keep_missing=False,   # these tests cover the original full-snapshot behaviour
    )
    r = FakeRedis()
    svc = CsvFeedService(cfg, r, FakeLoader({"f1": feed}))
    return svc, feed, r, root, state


def drop(root, name, body):
    (root / name).write_text(body, encoding="utf-8")


def published_ops(r):
    return [json.loads(e["data"])["op"] for e in r.entries]


def published_rows(r):
    return [json.loads(e["data"])["row"] for e in r.entries]


# -- adopt ---


def test_adopt_records_a_baseline_and_publishes_nothing(env):
    svc, feed, r, root, state = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")

    assert svc.adopt(feed) == {"status": "adopted", "rows": 2}
    assert r.entries == []
    assert os.path.exists(svc._baseline_path(feed))


def test_process_without_a_baseline_refuses_and_says_to_seed(env):
    """Never an implicit full insert: that would double <t>_raw and hide a skipped seed."""
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    with pytest.raises(CSVReadError) as e:
        svc.process(feed)
    assert "seed" in str(e.value).lower()
    assert r.entries == []


# -- the daily delta ---


def test_second_drop_publishes_only_the_changes(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n4,d\n")
    svc.adopt(feed)

    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,B\n3,c\n")
    result = svc.process(feed)

    assert result["status"] == "success"
    assert published_ops(r) == ["U", "I", "D"]
    assert published_rows(r) == [
        {"K": "2", "NAME": "B"},
        {"K": "3", "NAME": "c"},
        {"K": "4", "NAME": "d"},   # the delete carries its last known image
    ]


def test_unchanged_drop_publishes_nothing(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    svc.process(feed)
    assert r.entries == []


def test_rerunning_the_same_drop_is_a_no_op(env):
    """Idempotent by construction: the baseline advanced, so the file now diffs to
    nothing. Two drops of the same day cannot double-apply."""
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,A\n")
    svc.process(feed)
    before = len(r.entries)
    svc.process(feed)
    assert len(r.entries) == before


def test_published_rows_carry_source_column_names(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,z\n")
    svc.process(feed)
    assert set(published_rows(r)[0]) == {"K", "NAME"}


def test_commitseq_is_in_the_csv_band_and_shared_by_the_load(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,z\n2,y\n")
    svc.process(feed)

    seqs = {int(json.loads(e["data"])["commitseq"], 16) for e in r.entries}
    assert len(seqs) == 1
    assert seqs.pop() >= CSV_BAND


def test_commit_ts_comes_from_the_file_name(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,z\n")
    svc.process(feed)
    assert json.loads(r.entries[0]["data"])["commit_ts"].startswith("2026-09-29")


# -- baseline advance ordering ---


def test_baseline_is_not_advanced_when_the_publish_is_interrupted(env):
    """The ordering the whole design rests on. Stop mid-publish, and the next run must
    see the same drop as still pending rather than skipping it."""
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    baseline_before = open(svc._baseline_path(feed), encoding="utf-8").read()

    drop(root, "T_2026-09-29.csv", "K,NAME\n1,z\n2,y\n")
    svc.running = False
    result = svc.process(feed)

    assert result["status"] == "interrupted"
    assert open(svc._baseline_path(feed), encoding="utf-8").read() == baseline_before


def test_a_failed_read_leaves_the_baseline_alone(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    baseline_before = open(svc._baseline_path(feed), encoding="utf-8").read()

    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2\n")   # short row
    with pytest.raises(CSVReadError):
        svc.process(feed)

    assert open(svc._baseline_path(feed), encoding="utf-8").read() == baseline_before


def test_scan_records_the_error_and_keeps_going(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")   # no baseline -> process raises
    assert svc.scan(force=True) == 0
    status = json.loads(r.hashes["ct.csv.status"]["T"])
    assert status["action"] == "error"


def test_scan_skips_a_drop_older_than_its_baseline(env):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    assert svc.scan() == 0


# -- business date ---


def test_business_date_from_filename():
    assert business_date(_feed("filename"), "/x/T_2026-09-29.csv") == datetime(2026, 9, 29, tzinfo=timezone.utc)


def test_business_date_from_compact_filename():
    assert business_date(_feed("filename"), "/x/T_20260929.csv.gz") == datetime(2026, 9, 29, tzinfo=timezone.utc)


def test_business_date_missing_from_filename_is_an_error():
    """Silently falling back to mtime would scatter a night's delta into the wrong
    <t>_raw partition, which only shows up months later when the TTL drops it early."""
    with pytest.raises(CSVReadError):
        business_date(_feed("filename"), "/x/T.csv")


def test_business_date_from_mtime(tmp_path):
    p = tmp_path / "T.csv"
    p.write_text("x")
    assert business_date(_feed("mtime"), str(p)).tzinfo is timezone.utc


def _feed(mode):
    return CsvFeed(
        id="f", name="T", source_schema="CSV", source_table="t", file="T.csv",
        delimiter=",", encoding="utf-8-sig", null_token="", business_date_from=mode,
        primary_key_columns=("K",), source_columns=COLUMNS,
    )


# -- the real daily shape: dated drops accumulating under a glob ---


@pytest.fixture
def glob_env(env):
    svc, feed, r, root, state = env
    dated = CsvFeed(**{**feed.__dict__, "file": "T_*.csv"})
    svc._loader = FakeLoader({"f1": dated})
    return svc, dated, r, root


def test_day_two_drop_is_picked_up_and_diffed_against_day_one(glob_env):
    svc, feed, r, root = glob_env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)

    drop(root, "T_2026-09-30.csv", "K,NAME\n1,a\n2,B\n3,c\n")
    # The drop must be newer than the baseline adopt just wrote. Written in the same
    # clock tick it is not, and the test failed about half the time on Windows; in
    # production a day separates the two.
    baseline_mtime = os.path.getmtime(svc._baseline_path(feed))
    os.utime(root / "T_2026-09-30.csv", (baseline_mtime + 1, baseline_mtime + 1))
    assert svc.scan() == 1

    assert published_ops(r) == ["U", "I"]
    assert json.loads(r.entries[0]["data"])["commit_ts"].startswith("2026-09-30")


def test_older_drop_landing_late_does_not_win(glob_env):
    """A re-copied older file must not be mistaken for today's: the glob picks by name."""
    svc, feed, r, root = glob_env
    drop(root, "T_2026-09-30.csv", "K,NAME\n1,new\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-28.csv", "K,NAME\n1,old\n")
    svc.scan(force=True)
    assert r.entries == []


def test_nothing_dropped_yet_is_not_an_error(glob_env):
    svc, feed, r, root = glob_env
    assert svc.scan() == 0
    assert "ct.csv.status" not in r.hashes


# -- missing_rows = keep (the default for converted feeds) ---


def _keep(env):
    import dataclasses
    svc, feed, r, root, state = env
    feed = dataclasses.replace(feed, keep_missing=True)
    svc._loader = FakeLoader({"f1": feed})
    return svc, feed, r, root, state


def test_keep_mode_publishes_no_deletes(env):
    svc, feed, r, root, _ = _keep(env)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n4,d\n")
    svc.adopt(feed)

    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,B\n3,c\n")
    svc.process(feed)

    assert published_ops(r) == ["U", "I"]          # key 4 is missing but not deleted
    status = json.loads(r.hashes[svc._cfg.status_key][feed.name])
    assert status["deletes"] == 0 and status["missing_kept"] == 1


def test_keep_mode_baseline_is_everything_seen(env):
    """A file of only new and changed rows must not shrink the baseline, or a row left
    out today would come back as an insert tomorrow."""
    svc, feed, r, root, _ = _keep(env)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)

    drop(root, "T_2026-09-29.csv", "K,NAME\n3,c\n")          # only a new row
    svc.process(feed)
    assert published_ops(r) == ["I"]

    from reader import read_baseline
    assert [row["K"] for row in read_baseline(svc._baseline_path(feed))] == ["1", "2", "3"]

    r.entries.clear()
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n3,c\n")  # full file, nothing new
    svc.process(feed)
    assert published_ops(r) == []
    assert not os.path.exists(svc._staging_path(feed))
