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

    def hgetall(self, key):
        return dict(self.hashes.get(key, {}))

    def hdel(self, key, *fields):
        h = self.hashes.get(key, {})
        return sum(1 for f in fields if h.pop(f, None) is not None)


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
    def __init__(self, feeds, names=None):
        self._feeds = feeds
        self._names = names

    def feed_names(self):
        if isinstance(self._names, Exception):
            raise self._names
        return dict(self._names or {})

    def refresh(self):
        return True

    def snapshot(self):
        return dict(self._feeds)


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "drop"
    state = tmp_path / "state"
    work = tmp_path / "work"
    root.mkdir()
    state.mkdir()
    work.mkdir()
    monkeypatch.setenv("CSV_ROOT", str(root))
    monkeypatch.setenv("CSV_STATE_DIR", str(state))
    monkeypatch.setenv("CSV_WORK_DIR", str(work))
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


def test_final_state_feed_publishes_in_the_final_band(env):
    """A ship feed (final_state) must land above every plan load on the shared table."""
    import dataclasses
    from sequence import FINAL_BAND
    svc, feed, r, root, _ = env
    feed = dataclasses.replace(feed, final_state=True)
    svc._loader = FakeLoader({"f1": feed})
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,z\n")
    svc.process(feed)

    seqs = {int(json.loads(e["data"])["commitseq"], 16) for e in r.entries}
    assert len(seqs) == 1 and seqs.pop() >= FINAL_BAND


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


# -- temporary files on the work dir, baselines only in the state dir (plan Task 3) ---


def test_state_dir_holds_only_baselines_after_a_run(env):
    svc, feed, r, root, state = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,B\n")
    svc.process(feed)
    assert sorted(os.listdir(state)) == [f"{feed.slug}.baseline.jsonl"]


def test_keep_mode_merge_also_stays_off_the_state_dir(env):
    svc, feed, r, root, state = _keep(env)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")         # key 2 missing: merge runs
    svc.process(feed)
    assert sorted(os.listdir(state)) == [f"{feed.slug}.baseline.jsonl"]


def test_staging_and_sort_chunks_are_written_in_the_work_dir(env, monkeypatch):
    import service as service_mod
    svc, feed, r, root, state = env
    seen = []
    real_stage = service_mod.stage_snapshot
    real_sorted = service_mod.sorted_rows

    def stage(rows, path):
        seen.append(("stage", os.path.dirname(path)))
        return real_stage(rows, path)

    def sort(rows, pk, tmpdir, chunk_rows):
        seen.append(("sort", os.path.dirname(tmpdir)))
        return real_sorted(rows, pk, tmpdir, chunk_rows)

    monkeypatch.setattr(service_mod, "stage_snapshot", stage)
    monkeypatch.setattr(service_mod, "sorted_rows", sort)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    work = svc._cfg.work_dir
    assert seen == [("sort", work), ("stage", work)]


def test_startup_cleanup(env):
    svc, feed, r, root, state = env
    work = svc._cfg.work_dir
    baseline = state / "f1.baseline.jsonl"
    baseline.write_text("{}\n")
    for name in ("f1.staging.jsonl", "f2.staging.jsonl.merged", "f3.baseline.jsonl.tmp"):
        (state / name).write_text("x")
    (state / "tmpab12cd").mkdir()
    (state / "tmpab12cd" / "run-0.jsonl").write_text("x")
    os.makedirs(os.path.join(work, "tmpzz"))
    open(os.path.join(work, "f9.staging.jsonl"), "w").write("x")

    svc.startup_cleanup()

    assert sorted(os.listdir(state)) == ["f1.baseline.jsonl"]
    assert baseline.read_text() == "{}\n"
    assert os.listdir(work) == []


def test_startup_cleanup_creates_a_missing_work_dir(env):
    import shutil as _shutil
    svc, *_ = env
    _shutil.rmtree(svc._cfg.work_dir)
    svc.startup_cleanup()
    assert os.path.isdir(svc._cfg.work_dir)


# -- skip the merge when nothing went missing (plan Task 4) ---


@pytest.fixture
def merge_spy(monkeypatch):
    import service as service_mod
    calls = []
    real = service_mod.merge_baseline

    def spy(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(service_mod, "merge_baseline", spy)
    return calls


def test_keep_mode_with_nothing_missing_promotes_staging_without_merging(env, merge_spy, monkeypatch):
    import service as service_mod
    svc, feed, r, root, _ = _keep(env)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)
    promoted = []
    real_promote = service_mod.promote_baseline

    def promote(staging, baseline):
        promoted.append((staging, list(open(staging, encoding="utf-8"))))
        return real_promote(staging, baseline)

    monkeypatch.setattr(service_mod, "promote_baseline", promote)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,B\n3,c\n")   # every baseline row present
    svc.process(feed)

    assert merge_spy == []
    assert published_ops(r) == ["U", "I"]
    assert promoted[0][0] == svc._staging_path(feed)                # staging itself, not .merged
    assert list(open(svc._baseline_path(feed), encoding="utf-8")) == promoted[0][1]
    from reader import read_baseline
    assert [row["K"] for row in read_baseline(svc._baseline_path(feed))] == ["1", "2", "3"]


def test_keep_mode_with_a_row_missing_still_merges(env, merge_spy):
    svc, feed, r, root, _ = _keep(env)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.process(feed)
    assert merge_spy == [1]
    from reader import read_baseline
    assert [row["K"] for row in read_baseline(svc._baseline_path(feed))] == ["1", "2"]


def test_delete_mode_never_merges(env, merge_spy):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.process(feed)
    assert merge_spy == []
    assert published_ops(r) == ["D"]


def test_keep_mode_log_line_says_missing_kept(env, caplog):
    import logging
    svc, feed, r, root, _ = _keep(env)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n2,b\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    with caplog.at_level(logging.INFO, logger="service"):
        svc.process(feed)
    line = next(m for m in caplog.messages if "published in" in m)
    assert "missing_kept=1" in line and "D=" not in line


# -- running status (plan Task 5) ---


def test_status_is_running_while_a_feed_is_processed(env, monkeypatch):
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    svc.adopt(feed)
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,b\n")
    during = []
    real_publish = svc._publisher.publish

    def publish(msgs, should_continue=lambda: True):
        during.append(json.loads(r.hashes[svc._cfg.status_key][feed.name]))
        return real_publish(msgs, should_continue)

    monkeypatch.setattr(svc._publisher, "publish", publish)
    svc.process(feed)

    assert during[0]["action"] == "running"
    assert during[0]["file"] == "T_2026-09-29.csv" and during[0]["started_at"]
    assert json.loads(r.hashes[svc._cfg.status_key][feed.name])["action"] == "publish"


def test_adopt_marks_the_feed_running_then_adopted(env, monkeypatch):
    import service as service_mod
    svc, feed, r, root, _ = env
    drop(root, "T_2026-09-29.csv", "K,NAME\n1,a\n")
    during = []
    real_promote = service_mod.promote_baseline

    def promote(staging, baseline):
        during.append(json.loads(r.hashes[svc._cfg.status_key][feed.name])["action"])
        return real_promote(staging, baseline)

    monkeypatch.setattr(service_mod, "promote_baseline", promote)
    svc.adopt(feed)
    assert during == ["running"]
    assert json.loads(r.hashes[svc._cfg.status_key][feed.name])["action"] == "adopt"


# -- status prune ---


def _status(r, name, feed_id):
    r.hset("ct.csv.status", name, json.dumps({"feed_id": feed_id, "at": "2026-10-20T02:39:59+00:00",
                                              "action": "error", "error": "no baseline"}))


def _prune_svc(names):
    r = FakeRedis()
    _status(r, "kept", "a")             # enabled feed
    _status(r, "disabled", "b")         # disabled feed: still in ct-api's full list
    _status(r, "zz_test", "gone")       # deleted feed
    _status(r, "old_name", "c")         # feed c renamed to new_name
    r.hset("ct.csv.status", "odd", "not json")
    return CsvFeedService(Config(), r, FakeLoader({}, names)), r


def test_prune_drops_deleted_and_renamed_feeds_only():
    svc, r = _prune_svc({"a": "kept", "b": "disabled", "c": "new_name"})
    assert svc.prune_status() == 2
    assert set(r.hashes["ct.csv.status"]) == {"kept", "disabled", "odd"}


@pytest.mark.parametrize("names", [{}, RuntimeError("ct-api down")])
def test_prune_does_nothing_when_feeds_cannot_be_listed(names):
    svc, r = _prune_svc(names)
    assert svc.prune_status() == 0
    assert len(r.hashes["ct.csv.status"]) == 5
