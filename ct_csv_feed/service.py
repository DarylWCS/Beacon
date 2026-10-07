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

Usage:
    python service.py                  # watch the drop folder (the container's CMD)
    python service.py run-once [FEED]  # one pass now, ignoring mtimes
    python service.py adopt [FEED]     # record current files as baselines, publish nothing

See docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md.
"""

import glob
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
import time
from datetime import datetime, timezone

import redis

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
    def __init__(self, cfg: Config, redis_client, loader: FeedLoader):
        self._cfg = cfg
        self._r = redis_client
        self._loader = loader
        self._publisher = Publisher(redis_client, cfg)
        self._last_refresh = 0.0
        self.running = True

    # -- paths ---

    def _baseline_path(self, feed: CsvFeed) -> str:
        return os.path.join(self._cfg.state_dir, f"{feed.slug}.baseline.jsonl")

    def _staging_path(self, feed: CsvFeed) -> str:
        # Container-local disk: the staging file is several GB for the big tables, and
        # writing it through the Windows bind mount ran at 12-100 MB/min.
        return os.path.join(self._cfg.work_dir, f"{feed.slug}.staging.jsonl")

    def _source_path(self, feed: CsvFeed, must_exist: bool = True) -> str:
        return resolve_snapshot(self._cfg.csv_root, feed.file, must_exist)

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

    def process(self, feed: CsvFeed) -> dict:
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
        stamp = LoadStamp.for_load(business_date(feed, src))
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

    def scan(self, only: str | None = None, force: bool = False) -> int:
        """One pass over every csv feed. Returns how many were processed."""
        processed = 0
        for feed in self._loader.snapshot().values():
            if not self.running:
                break
            if only and feed.name != only and feed.id != only:
                continue
            try:
                if not force and not self._needs_run(feed):
                    continue
                self.process(feed)
                processed += 1
            except Exception as exc:
                logger.exception("csv feed %s failed", feed.name)
                self._write_status(feed, action="error", error=str(exc)[:2000])
        return processed

    def run(self) -> None:
        os.makedirs(self._cfg.state_dir, exist_ok=True)
        logger.info(
            "ct-csv-feed watching %s (state=%s, stream=%s)",
            self._cfg.csv_root, self._cfg.state_dir, self._cfg.replica_stream,
        )
        while self.running:
            self.refresh_feeds()
            self.scan()
            # Sleep in slices so SIGTERM is honoured promptly rather than after a
            # whole scan interval.
            deadline = time.monotonic() + self._cfg.scan_interval_s
            while self.running and time.monotonic() < deadline:
                time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))

    def stop(self, *_):
        logger.info("Shutting down; will finish the current chunk and stop")
        self.running = False


def build(cfg: Config) -> CsvFeedService:
    r = redis.from_url(cfg.redis_url, decode_responses=True)
    loader = FeedLoader(cfg.ct_api_url, cfg.internal_token)
    return CsvFeedService(cfg, r, loader)


def main(argv: list[str]) -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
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
        count = svc.scan(only=target, force=True)
        logger.info("run-once processed %d feed(s)", count)
        return 0

    if command == "adopt":
        feeds = [f for f in svc._loader.snapshot().values() if not target or f.name == target or f.id == target]
        if not feeds:
            logger.error("No csv feed matches %r", target)
            return 2
        for feed in feeds:
            try:
                svc.adopt(feed)
            except Exception:
                logger.exception("adopt failed for %s", feed.name)
                return 1
        return 0

    logger.error("Unknown command %r. Use: watch | run-once [FEED] | adopt [FEED]", command)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
