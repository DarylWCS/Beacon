"""ct-csv-feed -- turns daily CSV snapshots into ct.replica changes.

Per feed, per drop:
  1. read today's file, projected to the feed's source columns, nulls coerced
  2. external-sort it by primary key and stage it (this file becomes tomorrow's baseline)
  3. merge-join it against yesterday's baseline -> I / U / D, unchanged rows dropped
  4. publish the changes to ct.replica, throttled by the stream's length
  5. only then promote the staged file to be the new baseline

Step 5 is last on purpose: the baseline advances only after every change is on the
stream, the same ordering the CDC poller uses for its offset. A crash anywhere before it
re-diffs the same day and re-publishes -- at-least-once, never lost.

The initial load is *not* done here. A full snapshot of every table would overrun
ct.replica's MAXLEN, so it goes through ct-batch's cdc seed (Seed Now) straight into
ClickHouse. Run `adopt` once per feed afterwards to record the seeded file as the first
baseline.

An audit-sourced feed (source_config.audit, see audit.py) works differently: its change
source is a CSnx audit file (SCWA_*), loaded from an AUDIT_ID watermark; the drop is the
snapshot that seeds its first load and checks it. No diff, no baseline, no adopt.

Usage:
    python service.py                  # watch the drop folder (the container's CMD)
    python service.py run-once [FEED]  # one pass now, ignoring mtimes
    python service.py adopt [FEED]     # record current files as baselines, publish nothing
    python service.py reconcile FEED [--at ISO-TIME]
                                       # audit feed: the derived state against the snapshot,
                                       # as of its extract time (searched for when not given)

See docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md.
"""

import functools
import glob
import json
import logging
import multiprocessing
import os
import shutil
import signal
import sys
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from typing import Callable

import redis

import audit
from config import BUSINESS_DATE_RE, Config
from diff import DiffStats, diff_changes, merge_baseline
from feeds import CsvFeed, FeedLoader
from publisher import LoadStamp, Publisher, messages
from reader import (
    CSVReadError,
    promote_baseline,
    read_baseline,
    read_rows,
    resolve_snapshot,
    sorted_rows,
    stage_snapshot,
)

logger = logging.getLogger(__name__)


def business_date(feed: CsvFeed, path: str) -> datetime:
    """The date the snapshot describes, which <t>_raw partitions and expires by.

    From the file name when it carries one (SCWT_TASK_2026-09-29.csv), else the file's
    mtime. A name that is supposed to carry a date but does not is an error rather than
    a silent fall back to mtime: getting this wrong scatters a night's delta into the
    wrong partition, which only shows up months later when the TTL drops it early.
    """
    if feed.business_date_from == "mtime":
        return datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc)
    m = BUSINESS_DATE_RE.search(os.path.basename(path))
    if not m:
        raise CSVReadError(
            f"{path}: business_date_from='filename' but the name carries no YYYY-MM-DD "
            f"(or YYYYMMDD) date. Rename the drop, or set source_config.business_date_from "
            f"to 'mtime'."
        )
    year, month, day = (int(g) for g in m.groups())
    return datetime(year, month, day, tzinfo=timezone.utc)


class CsvFeedService:
    def __init__(self, cfg: Config, redis_client, loader: FeedLoader | None,
                 should_run: Callable[[], bool] | None = None):
        self._cfg = cfg
        self._r = redis_client
        self._loader = loader
        self._publisher = Publisher(redis_client, cfg)
        self._last_refresh = 0.0
        self._running = True
        # In a worker process, the parent's stop Event (see _init_worker): the parent
        # handles SIGTERM, and every worker stops at its next chunk boundary.
        self._should_run = should_run

    @property
    def running(self) -> bool:
        return self._running and (self._should_run is None or self._should_run())

    @running.setter
    def running(self, value: bool) -> None:
        self._running = value

    # -- paths ---

    def _baseline_path(self, feed: CsvFeed) -> str:
        return os.path.join(self._cfg.state_dir, f"{feed.slug}.baseline.jsonl")

    def _staging_path(self, feed: CsvFeed) -> str:
        # Container-local disk: the staging file is several GB for the big tables, and
        # writing it through the Windows bind mount ran at 12-100 MB/min.
        return os.path.join(self._cfg.work_dir, f"{feed.slug}.staging.jsonl")

    def _source_path(self, feed: CsvFeed, must_exist: bool = True) -> str:
        return resolve_snapshot(self._cfg.csv_root, feed.file, must_exist)

    def _audit_path(self, feed: CsvFeed, must_exist: bool = True) -> str:
        return resolve_snapshot(self._cfg.csv_root, feed.audit.file, must_exist)

    def _audit_state_path(self, feed: CsvFeed) -> str:
        return os.path.join(self._cfg.state_dir, f"{feed.slug}.audit.json")

    # -- status ---

    def _write_status(self, feed: CsvFeed, **fields) -> None:
        """Per-feed status in a Redis hash, the pattern cdc-service (ct.cdc.status) and
        the replica writers (ct.replica.status.<mode>) already use."""
        try:
            self._r.hset(
                self._cfg.status_key,
                feed.name,
                json.dumps({"feed_id": feed.id, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **fields}),
            )
        except Exception:
            logger.warning("Failed to write status for feed %s", feed.name, exc_info=True)

    def prune_status(self) -> int:
        """Drop ct.csv.status entries whose feed is gone: deleted, or renamed (the entry
        is keyed by name, so a rename leaves the old one behind). Returns how many went.

        Asks ct-api for every feed, not just the enabled csv ones the loader keeps, so a
        disabled feed keeps its last status. Does nothing if ct-api cannot be read or
        returns no feeds at all: an empty answer is far more likely a fault than a
        system with every feed deleted, and pruning on it would wipe the hash.
        """
        try:
            names = self._loader.feed_names()
        except Exception:
            logger.warning("Status prune skipped: could not list feeds", exc_info=True)
            return 0
        if not names:
            logger.warning("Status prune skipped: ct-api returned no feeds")
            return 0
        try:
            entries = self._r.hgetall(self._cfg.status_key)
        except Exception:
            logger.warning("Status prune skipped: could not read %s", self._cfg.status_key, exc_info=True)
            return 0
        stale = []
        for field_name, raw in entries.items():
            field_name = field_name.decode() if isinstance(field_name, bytes) else field_name
            try:
                feed_id = str(json.loads(raw)["feed_id"])
            except (ValueError, KeyError, TypeError):
                continue  # not ours to judge
            if names.get(feed_id) != field_name:
                stale.append(field_name)
        if stale:
            self._r.hdel(self._cfg.status_key, *stale)
            logger.info("Removed status of %d deleted or renamed feed(s): %s", len(stale), ", ".join(sorted(stale)))
        return len(stale)

    # -- startup ---

    # Left in the state dir by an interrupted run before staging moved to the work dir,
    # or by an interrupted cross-device promote. Rebuilt from the CSV on the next run.
    _STATE_LEFTOVERS = ("*.staging.jsonl", "*.staging.jsonl.merged", "*.baseline.jsonl.tmp")

    def startup_cleanup(self) -> None:
        """Empty the work dir and clear interrupted-run leftovers from the state dir.

        Only for the long-running service (`watch`): a `run-once` or `adopt` started with
        `docker compose exec` beside it must not delete the files its feeds are using.
        Never touches *.baseline.jsonl. Config refuses a work dir that overlaps the state
        dir or the drop folder, so emptying it cannot reach either.
        """
        os.makedirs(self._cfg.work_dir, exist_ok=True)
        for name in os.listdir(self._cfg.work_dir):
            path = os.path.join(self._cfg.work_dir, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                os.remove(path)
        removed = 0
        for pattern in self._STATE_LEFTOVERS:
            for path in glob.glob(os.path.join(self._cfg.state_dir, pattern)):
                os.remove(path)
                removed += 1
        for path in glob.glob(os.path.join(self._cfg.state_dir, "tmp*")):
            if os.path.isdir(path):           # sort-chunk dirs from tempfile, pre-work-dir
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
        if removed:
            logger.info("Removed %d leftover file(s) or dir(s) from %s", removed, self._cfg.state_dir)

    # -- one feed ---

    def _needs_run(self, feed: CsvFeed) -> bool:
        """A drop is new when the source file is newer than the baseline we built from
        the last one. Promoting the baseline makes it the newer file, so a processed
        drop is not reprocessed until the customer lands a fresh one."""
        if feed.audit:
            # An audit feed runs when its audit file is newer than the last load of it.
            try:
                src = self._audit_path(feed)
            except CSVReadError:
                return False
            state = self._audit_state_path(feed)
            return not os.path.exists(state) or os.path.getmtime(src) > os.path.getmtime(state)
        try:
            src = self._source_path(feed)
        except CSVReadError:
            return False   # nothing dropped yet; not an error, just nothing to do
        baseline = self._baseline_path(feed)
        if not os.path.exists(baseline):
            return True   # let process() fail with the actionable "not seeded" message
        return os.path.getmtime(src) > os.path.getmtime(baseline)

    def _stage_today(self, feed: CsvFeed, src: str, tmpdir: str) -> tuple[str, int]:
        """Sort today's file once and write it where it can be read back twice: as the
        'today' side of the diff, and -- after a successful publish -- as the baseline."""
        staging = self._staging_path(feed)
        rows = read_rows(src, feed.source_columns, feed.delimiter, feed.encoding, feed.null_token)
        if feed.trim_char:
            rows = (audit.trim_row(r) for r in rows)
        count = stage_snapshot(
            sorted_rows(rows, feed.primary_key_columns, tmpdir, self._cfg.sort_chunk_rows),
            staging,
        )
        return staging, count

    def adopt(self, feed: CsvFeed) -> dict:
        """Record the current file as the baseline without publishing anything.

        Run once per feed straight after the cdc seed: the seed loaded this very file
        into ClickHouse, so the correct baseline is this file and the correct delta is
        nothing. Deliberately a separate command rather than something `process` does on
        its own -- an automatic adopt would turn "nobody ever seeded this table" into a
        silent no-op instead of a loud failure.
        """
        src = self._source_path(feed)
        self._write_running(feed, src)
        with tempfile.TemporaryDirectory(dir=self._cfg.work_dir) as tmpdir:
            staging, count = self._stage_today(feed, src, tmpdir)
            promote_baseline(staging, self._baseline_path(feed))
        logger.info("Adopted %s as the baseline for %s (%d rows, nothing published)", src, feed.name, count)
        self._write_status(feed, action="adopt", rows=count, file=os.path.basename(src))
        return {"status": "adopted", "rows": count}

    def _write_running(self, feed: CsvFeed, src: str) -> None:
        """Mark the feed as in progress. The publish / error / interrupted entry at the
        end overwrites it, so ct.csv.status shows which feeds are running right now."""
        self._write_status(
            feed, action="running", file=os.path.basename(src),
            started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )

    # -- audit feeds ---

    def _audit_events(self, feed: CsvFeed, path: str, after_id: int = 0):
        return audit.read_events(path, feed.audit, feed.source_columns, delimiter=feed.delimiter,
                                 encoding=feed.encoding, null_token=feed.null_token,
                                 trim=feed.trim_char, after_id=after_id)

    def _snapshot_rows(self, feed: CsvFeed, path: str):
        rows = read_rows(path, feed.source_columns, feed.delimiter, feed.encoding, feed.null_token)
        return (audit.trim_row(r) for r in rows) if feed.trim_char else rows

    def audit_load(self, feed: CsvFeed) -> dict:
        """Publish the audit rows after the watermark. The first load (no watermark yet)
        also publishes the state at the start of the window, derived from the earliest
        rows and the snapshot. Two passes over the file: what each key did, then the
        changes. The watermark advances only after every message is on the stream, so an
        interrupted load is redone from the same point (the versions are the rows' own,
        so a redone change replaces itself)."""
        src = self._audit_path(feed)
        state_path = self._audit_state_path(feed)
        state = audit.AuditState.read(state_path)
        after = state.last_audit_id if state else 0
        if state is None:
            try:
                snapshot = self._source_path(feed)
            except CSVReadError:
                raise CSVReadError(
                    f"{feed.name}: the first audit load needs the snapshot {feed.file!r} in "
                    f"{self._cfg.csv_root}, taken with the audit pull: it supplies the pallets "
                    f"that did not change in the window") from None
        started = time.monotonic()
        self._write_running(feed, src)
        pk = feed.primary_key_columns

        tracks, first_ts, max_aid = audit.summarize(self._audit_events(feed, src, after), pk)
        if not tracks:
            logger.info("%s: no audit rows after AUDIT_ID %d in %s", feed.name, after, src)
            if state:
                os.utime(state_path)          # seen: not newer than the last load any more
            self._write_status(feed, action="audit", file=os.path.basename(src), published=0)
            return {"status": "nothing new", "published": 0}

        captured = datetime.now(timezone.utc)
        published = seeded = 0
        if state is None:
            t0 = audit.window_start(first_ts)
            seed = audit.start_state(tracks, self._snapshot_rows(feed, snapshot), pk)
            seeded = self._publisher.publish(
                audit.seed_messages(feed.id, feed.source_schema, feed.source_table, seed, t0, captured),
                should_continue=lambda: self.running)
            logger.info("%s: published the state at %s: %d rows", feed.name, audit.iso_z(t0), seeded)
        else:
            t0 = datetime.fromisoformat(state.t0)

        if self.running:
            chs = audit.changes(self._audit_events(feed, src, after), tracks, pk)
            published = self._publisher.publish(
                audit.change_messages(feed.id, feed.source_schema, feed.source_table, chs, captured),
                should_continue=lambda: self.running)

        if not self.running:
            logger.warning("%s: interrupted after %d seed + %d changes; watermark not advanced",
                           feed.name, seeded, published)
            self._write_status(feed, action="interrupted", published=seeded + published)
            return {"status": "interrupted", "published": seeded + published}

        pulls = (state.pulls if state else []) + [{
            "file": os.path.basename(src), "after_id": after, "last_audit_id": max_aid,
            "keys": len(tracks), "seeded": seeded, "published": published,
            "loaded_at": audit.iso_z(captured)}]
        audit.AuditState(max_aid, t0.isoformat(), audit.iso_z(captured), pulls).write(state_path)
        elapsed = time.monotonic() - started
        logger.info("%s: %d keys, %d seeded, %d changes published in %.0fs; watermark AUDIT_ID %d",
                    feed.name, len(tracks), seeded, published, elapsed, max_aid)
        self._write_status(feed, action="audit", file=os.path.basename(src), keys=len(tracks),
                           seeded=seeded, published=published, last_audit_id=max_aid,
                           seconds=round(elapsed, 1))
        return {"status": "success", "seeded": seeded, "published": published, "last_audit_id": max_aid}

    def audit_reconcile(self, feed: CsvFeed, at: datetime | None = None, step_minutes: int = 5,
                        span_hours: int = 12) -> audit.Reconcile:
        """The derived state against the snapshot as of its extract time, from the files
        alone (nothing is read from ClickHouse, nothing published): run it before the
        first load to check the derivation, after it to check the pull. Only facilities
        the snapshot holds are compared. Without `at`, every `step_minutes` within
        `span_hours` of the snapshot file's time is tried and the best is reported."""
        pk = feed.primary_key_columns
        snap_path = self._source_path(feed)
        fac = pk.index("FACL") if "FACL" in pk else None
        snapshot = {audit.key_of(r, pk): audit.row_hash(r) for r in self._snapshot_rows(feed, snap_path)}
        covered = {k[fac] for k in snapshot} if fac is not None else None
        tls = audit.timelines(self._audit_events(feed, self._audit_path(feed)), pk)
        facility_of = (lambda k: k[fac]) if fac is not None else (lambda k: None)
        if at is not None:
            return audit.reconcile(tls, snapshot, at, covered, facility_of)
        mtime = datetime.fromtimestamp(os.path.getmtime(snap_path), tz=timezone.utc)
        steps = int(span_hours * 60 / step_minutes)
        candidates = [mtime + timedelta(minutes=step_minutes * i) for i in range(-steps, steps + 1)]
        return audit.best_reconcile(tls, snapshot, candidates, covered, facility_of)

    def process(self, feed: CsvFeed) -> dict:
        if feed.audit:
            return self.audit_load(feed)
        src = self._source_path(feed)
        if not os.path.exists(src):
            raise CSVReadError(f"{src}: no such file")
        baseline = self._baseline_path(feed)
        if not os.path.exists(baseline):
            raise CSVReadError(
                f"{feed.name}: no baseline at {baseline}. Seed the table first "
                f"(Seed Now on the feed, which loads the file straight into ClickHouse), "
                f"then run `python service.py adopt {feed.name}` once to record it."
            )

        started = time.monotonic()
        stamp = LoadStamp.for_load(business_date(feed, src), final=feed.final_state)
        stats = DiffStats()
        self._write_running(feed, src)

        with tempfile.TemporaryDirectory(dir=self._cfg.work_dir) as tmpdir:
            staging, today_rows = self._stage_today(feed, src, tmpdir)

            changes = diff_changes(
                read_baseline(baseline),
                read_baseline(staging),
                feed.primary_key_columns,
                stats,
            )
            if feed.keep_missing:
                # Rows absent from this drop stay in ClickHouse: no D is published.
                # stats.deletes still counts them, reported below as missing_kept.
                changes = (c for c in changes if c.op != "D")
            msgs = messages(feed.id, feed.source_schema, feed.source_table, changes, stamp)
            published = self._publisher.publish(msgs, should_continue=lambda: self.running)

            if not self.running:
                # Shutting down mid-publish. The baseline stays where it was, so the
                # next start re-diffs this same drop and re-publishes from the top.
                logger.warning(
                    "%s: interrupted after %d of an unknown total; baseline not advanced",
                    feed.name, published,
                )
                self._write_status(feed, action="interrupted", published=published)
                return {"status": "interrupted", "published": published}

            if feed.keep_missing and stats.deletes:
                # The next baseline is everything seen so far, not just this drop, so a
                # file of only new and changed rows works as well as a full snapshot.
                # Only when a baseline row is missing today: with none missing, the
                # merge would reproduce today's staging file exactly (the usual case for
                # a full snapshot), and copying a multi-GB baseline for nothing was a
                # large part of the daily run. stats.deletes is complete here: the
                # publish loop drained the diff generator, deletes included.
                merged = staging + ".merged"
                stage_snapshot(
                    merge_baseline(read_baseline(baseline), read_baseline(staging),
                                   feed.primary_key_columns),
                    merged,
                )
                promote_baseline(merged, baseline)
                os.remove(staging)
            else:
                promote_baseline(staging, baseline)

        elapsed = time.monotonic() - started
        if feed.keep_missing:
            # Rows missing from the drop were kept, not deleted: say so, as the status does.
            summary = (f"I={stats.inserts} U={stats.updates} missing_kept={stats.deletes} "
                       f"unchanged={stats.unchanged}")
        else:
            summary = str(stats)
        logger.info(
            "%s: %s -> %d published in %.1fs (%d rows in file, commitseq=%x)",
            feed.name, summary, published, elapsed, today_rows, stamp.commitseq,
        )
        self._write_status(
            feed, action="publish", file=os.path.basename(src),
            rows=today_rows, published=published,
            inserts=stats.inserts, updates=stats.updates,
            deletes=0 if feed.keep_missing else stats.deletes,
            missing_kept=stats.deletes if feed.keep_missing else 0,
            unchanged=stats.unchanged, seconds=round(elapsed, 1),
            commit_ts=stamp.commit_ts.date().isoformat(),
        )
        return {"status": "success", "published": published, "rows": today_rows}

    # -- scanning ---

    def refresh_feeds(self, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and now - self._last_refresh < self._cfg.refresh_interval_s:
            return True
        self._last_refresh = now
        return self._loader.refresh()

    def _size_of(self, feed: CsvFeed) -> int:
        """Bytes in the feed's current drop (its audit file, for an audit feed); 0 when
        there is none."""
        try:
            return os.path.getsize(self._audit_path(feed) if feed.audit else self._source_path(feed))
        except (CSVReadError, OSError):
            return 0

    def _run_mode(self, feed: CsvFeed, mode: str) -> dict:
        """The work for one feed, in this process. The pool runs _run_feed instead."""
        if mode == "process":
            return self.process(feed)
        if mode == "adopt":
            return self.adopt(feed)
        raise ValueError(f"unknown mode {mode!r}")

    def _select(self, only: str | None) -> list[CsvFeed]:
        return [f for f in self._loader.snapshot().values()
                if not only or f.name == only or f.id == only]

    def _dispatcher(self, executor, workers: int, run_fn, stop_event=None,
                    retry_after_s: float = 0.0) -> "Dispatcher":
        return Dispatcher(executor, workers, run_fn, self._write_status, self._size_of, stop_event,
                          retry_after_s=retry_after_s)

    def scan(self, only: str | None = None, force: bool = False) -> int:
        """One pass over every csv feed, in this process. Returns how many succeeded.

        The same Dispatcher as the worker pool, with an executor that runs each feed
        inline: one code path for ordering, error status and stopping.
        """
        needs = (lambda f: True) if force else self._needs_run
        d = self._dispatcher(InlineExecutor(), 1, self._run_mode)
        done = d.run_all(self._select(only), "process", needs, should_continue=lambda: self.running)
        return sum(1 for _, ok, _ in done if ok)

    def _pool(self, stop_event) -> ProcessPoolExecutor:
        # spawn, not the platform default: fork would copy the parent's Redis connection
        # into every worker, and Python 3.14 changed the Linux default anyway. Workers
        # build their own state in _init_worker / _worker_service.
        ctx = multiprocessing.get_context("spawn")
        return ProcessPoolExecutor(
            max_workers=self._cfg.workers, mp_context=ctx,
            initializer=_init_worker, initargs=(stop_event,),
        )

    def run_pool(self, feeds: list[CsvFeed], mode: str) -> list[tuple[CsvFeed, bool, object]]:
        """run-once and adopt: every given feed through the worker pool, largest first;
        returns (feed, succeeded, result or exception) for each feed that ran."""
        stop_event = multiprocessing.get_context("spawn").Event()
        with self._pool(stop_event) as ex:
            d = self._dispatcher(ex, self._cfg.workers, functools.partial(_run_feed, self._cfg), stop_event)
            return d.run_all(feeds, mode, lambda f: True, should_continue=lambda: self.running)

    def run(self) -> None:
        """The container's main loop: watch for drops and keep up to CSV_WORKERS feeds
        running at once, largest file first."""
        os.makedirs(self._cfg.state_dir, exist_ok=True)
        logger.info(
            "ct-csv-feed watching %s (state=%s, work=%s, workers=%d, stream=%s)",
            self._cfg.csv_root, self._cfg.state_dir, self._cfg.work_dir,
            self._cfg.workers, self._cfg.replica_stream,
        )
        stop_event = multiprocessing.get_context("spawn").Event()
        with self._pool(stop_event) as ex:
            d = self._dispatcher(ex, self._cfg.workers, functools.partial(_run_feed, self._cfg), stop_event,
                                 retry_after_s=self._cfg.scan_interval_s)
            next_scan = 0.0
            next_prune = 0.0
            while self.running:
                if time.monotonic() >= next_prune:
                    self.prune_status()
                    next_prune = time.monotonic() + self._cfg.status_prune_interval_s
                # Look for new drops every scan interval, and as soon as a worker frees
                # a slot -- without globbing the drop folder every second.
                if time.monotonic() >= next_scan or d.any_done():
                    self.refresh_feeds()
                    d.tick(list(self._loader.snapshot().values()), self._needs_run)
                    next_scan = time.monotonic() + self._cfg.scan_interval_s
                time.sleep(1.0)
            logger.info("Stopping: %d feed(s) in flight will stop at their next chunk", len(d.in_flight))
            d.stop()
            d.drain()

    def stop(self, *_):
        logger.info("Shutting down; will finish the current chunk and stop")
        self.running = False


# -- the dispatcher ---


class InlineExecutor:
    """An executor that runs each task at submit time, in this process. Lets scan() and
    the tests use the Dispatcher without processes."""

    def submit(self, fn, *args, **kwargs) -> Future:
        fut: Future = Future()
        try:
            fut.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001 -- handed to the dispatcher, as a pool would
            fut.set_exception(exc)
        return fut


class Dispatcher:
    """Keeps up to `workers` feeds running, largest drop first, never one feed twice.

    Knows nothing about processes: `executor` is a ProcessPoolExecutor in the service,
    an InlineExecutor in scan(), and a fake in the tests. `run_fn(feed, mode)` is the
    work; its exceptions become an `error` status entry, exactly as scan() wrote them
    before the pool existed.
    """

    def __init__(self, executor, workers: int, run_fn, write_status, size_of, stop_event=None,
                 retry_after_s: float = 0.0, clock=time.monotonic):
        self._ex = executor
        self._slots = workers
        self._run_fn = run_fn
        self._write_status = write_status
        self._size_of = size_of
        self._stop_event = stop_event
        self._stopping = False
        # A failed feed keeps its old baseline, so it still "needs a run". Without a
        # back-off, a feed that fails at once (not seeded, a bad file) would be
        # resubmitted every time a slot frees -- every second in run(). Wait one scan
        # interval, as the serial service did.
        self._retry_after_s = retry_after_s
        self._clock = clock
        self._not_before: dict[str, float] = {}
        self.in_flight: dict[str, tuple[CsvFeed, Future, str]] = {}
        self.finished: list[tuple[CsvFeed, bool, object]] = []

    @property
    def free_slots(self) -> int:
        return self._slots - len(self.in_flight)

    def any_done(self) -> bool:
        return any(fut.done() for _, fut, _ in self.in_flight.values())

    def submit(self, feed: CsvFeed, mode: str = "process") -> None:
        if feed.id in self.in_flight:
            raise RuntimeError(f"{feed.name} is already in flight")
        self.in_flight[feed.id] = (feed, self._ex.submit(self._run_fn, feed, mode), mode)

    def _record(self, feed: CsvFeed, fut: Future, mode: str) -> None:
        exc = fut.exception()
        if exc is None:
            result = fut.result()
            logger.info("%s %s: %s", feed.name, mode, result)
            self.finished.append((feed, True, result))
            return
        logger.error("csv feed %s failed (%s): %s", feed.name, mode, exc, exc_info=exc)
        self._write_status(feed, action="error", error=str(exc)[:2000])
        self.finished.append((feed, False, exc))
        if self._retry_after_s:
            self._not_before[feed.id] = self._clock() + self._retry_after_s

    def collect(self) -> int:
        """Record every finished future and free its slot. Returns how many finished."""
        done = [fid for fid, (_, fut, _) in self.in_flight.items() if fut.done()]
        for fid in done:
            feed, fut, mode = self.in_flight.pop(fid)
            self._record(feed, fut, mode)
        return len(done)

    def _pending(self, feeds: list[CsvFeed], needs_run) -> list[CsvFeed]:
        pending = []
        now = self._clock()
        for feed in feeds:
            if feed.id in self.in_flight or self._not_before.get(feed.id, 0.0) > now:
                continue
            try:
                if needs_run(feed):
                    pending.append(feed)
            except Exception as exc:  # noqa: BLE001 -- one bad feed must not stop the rest
                logger.exception("csv feed %s: could not check for a new drop", feed.name)
                self._write_status(feed, action="error", error=str(exc)[:2000])
        # Largest drop first: the big tables start at once and the small ones fill the
        # other slots, so a run ends when its largest table ends, not after it.
        pending.sort(key=self._size_of, reverse=True)
        return pending

    def tick(self, feeds: list[CsvFeed], needs_run, mode: str = "process") -> list[CsvFeed]:
        """Collect finished feeds, then start pending ones while slots are free."""
        self.collect()
        if self._stopping:
            return []
        submitted = []
        for feed in self._pending(feeds, needs_run):
            if self.free_slots <= 0:
                break
            self.submit(feed, mode)
            submitted.append(feed)
        return submitted

    def run_all(self, feeds: list[CsvFeed], mode: str, needs_run, should_continue=lambda: True):
        """Run every feed that needs it, refilling slots as feeds finish, and wait for
        all of them. Stops submitting when should_continue turns false."""
        queue = self._pending(feeds, needs_run)
        start = len(self.finished)
        while queue or self.in_flight:
            if not should_continue():
                self.stop()
            while queue and self.free_slots > 0 and not self._stopping:
                self.submit(queue.pop(0), mode)
            if not self.in_flight:
                break
            wait([fut for _, fut, _ in self.in_flight.values()], return_when=FIRST_COMPLETED)
            self.collect()
        return self.finished[start:]

    def stop(self) -> None:
        """Submit nothing more, and tell running workers to stop at their next chunk."""
        self._stopping = True
        if self._stop_event is not None:
            self._stop_event.set()

    def drain(self) -> None:
        """Wait for every feed in flight and record it."""
        if self.in_flight:
            wait([fut for _, fut, _ in self.in_flight.values()])
        self.collect()


# -- worker processes ---

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

# Per worker process. A spawned worker imports this module fresh, so these start empty
# in each one; the dict is keyed by pid so a test can stand in for several processes.
_STOP = None
_SERVICES: dict[int, CsvFeedService] = {}


def _init_worker(stop_event) -> None:
    """Runs once in each worker process as it starts."""
    global _STOP
    # The parent alone handles SIGTERM and Ctrl-C, and stops the workers through the
    # Event; a worker that died on the signal itself would lose its chunk boundary.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    _STOP = stop_event
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                        format=LOG_FORMAT.replace("[%(name)s]", "[%(name)s pid=%(process)d]"))


def _worker_should_run() -> bool:
    return _STOP is None or not _STOP.is_set()


def _worker_service(cfg: Config) -> CsvFeedService:
    """This process's service: its own Redis client and publisher, built on first use."""
    pid = os.getpid()
    svc = _SERVICES.get(pid)
    if svc is None:
        svc = CsvFeedService(cfg, redis.from_url(cfg.redis_url, decode_responses=True),
                             loader=None, should_run=_worker_should_run)
        _SERVICES[pid] = svc
    return svc


def _run_feed(cfg: Config, feed: CsvFeed, mode: str) -> dict:
    """The pool's task: process or adopt one feed in this worker process. Returns the
    status dict or raises; the dispatcher in the parent records either."""
    if mode not in ("process", "adopt"):
        raise ValueError(f"unknown mode {mode!r}")
    return _worker_service(cfg)._run_mode(feed, mode)


def _ping() -> tuple[int, bool]:
    """(pid, initializer ran) -- for the spawn smoke test."""
    return os.getpid(), _STOP is not None


def build(cfg: Config) -> CsvFeedService:
    r = redis.from_url(cfg.redis_url, decode_responses=True)
    loader = FeedLoader(cfg.ct_api_url, cfg.internal_token)
    return CsvFeedService(cfg, r, loader)


def main(argv: list[str]) -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format=LOG_FORMAT)
    cfg = Config()
    os.makedirs(cfg.state_dir, exist_ok=True)
    os.makedirs(cfg.work_dir, exist_ok=True)
    svc = build(cfg)
    signal.signal(signal.SIGTERM, svc.stop)
    signal.signal(signal.SIGINT, svc.stop)

    command = argv[0] if argv else "watch"
    target = argv[1] if len(argv) > 1 else None

    if command == "watch":
        svc.startup_cleanup()
        svc.run()
        return 0

    if not svc.refresh_feeds(force=True):
        logger.error("Could not load feeds from %s", cfg.ct_api_url)
        return 2

    if command == "run-once":
        feeds = svc._select(target)
        if target and not feeds:
            logger.error("No csv feed matches %r", target)
            return 2
        done = svc.run_pool(feeds, "process")
        ok = sum(1 for _, succeeded, _ in done if succeeded)
        logger.info("run-once processed %d feed(s), %d failed", ok, len(done) - ok)
        return 0 if ok == len(done) else 1

    if command == "adopt":
        feeds = svc._select(target)
        if not feeds:
            logger.error("No csv feed matches %r", target)
            return 2
        # Every feed is attempted; a failure no longer stops the rest (plan P9).
        done = svc.run_pool(feeds, "adopt")
        failed = [f.name for f, succeeded, _ in done if not succeeded]
        if failed:
            logger.error("adopt failed for %s", ", ".join(failed))
            return 1
        return 0

    if command == "reconcile":
        feeds = [f for f in svc._select(target) if f.audit] if target else []
        if not feeds:
            logger.error("reconcile needs an audit-sourced feed: reconcile FEED [--at ISO-TIME]")
            return 2
        at = None
        if "--at" in argv:
            at = datetime.fromisoformat(argv[argv.index("--at") + 1])
            at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        r = svc.audit_reconcile(feeds[0], at)
        logger.info("%s reconcile %s", feeds[0].name, r.summary())
        for label, keys in (("missing", r.missing), ("extra", r.extra), ("different", r.different)):
            if keys:
                logger.info("  %s, first %d: %s", label, min(10, len(keys)), keys[:10])
        return 0 if r.differences == 0 else 1

    logger.error("Unknown command %r. Use: watch | run-once [FEED] | adopt [FEED] | reconcile FEED", command)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
