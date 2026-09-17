"""Run lifecycle for one batch feed execution.

Flow:
  1. Acquire pg advisory lock on the feed (skip if already running).
  2. Insert batch_feed_runs row (status='running') with config_snapshot.
  3. Open Source and Sink, call sink.begin_run().
  4. Stream batches from source -> apply transforms -> sink.write_batch().
  5. sink.commit_run() to finalize (no-op for snapshot_append/incremental).
  6. Update run row (success/failed) and feed.watermark_value on success.

Mode-specific behavior lives in the Sink. The runner is sink-agnostic.

Cancellation is cooperative: the runner checks self._cancel between batches.
"""

import json
import logging
import threading
import time
import zlib
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from conn_config import ConnConfig
from db import get_config_connection
from feed_loader import BatchFeed
from sinks import REGISTRY as SINK_REGISTRY
from sinks.base import RunContext
from sources import REGISTRY as SOURCE_REGISTRY
from transform import apply_transform

logger = logging.getLogger(__name__)


class RunCancelled(Exception):
    pass


class FeedRunner:
    def __init__(self, config, connection_client=None) -> None:
        self._config = config
        self._connection_client = connection_client
        self._cancel_flags: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def request_cancel(self, feed_id: str) -> None:
        with self._lock:
            ev = self._cancel_flags.get(feed_id)
        if ev:
            ev.set()
            logger.info("Cancel requested for feed_id=%s", feed_id)

    # --------- run lifecycle ---------

    def run(self, feed: BatchFeed, triggered_by: str = "schedule") -> dict:
        cancel_event = threading.Event()
        with self._lock:
            self._cancel_flags[feed.id] = cancel_event

        try:
            return self._run_inner(feed, triggered_by, cancel_event)
        finally:
            with self._lock:
                self._cancel_flags.pop(feed.id, None)

    def _run_inner(self, feed: BatchFeed, triggered_by: str, cancel: threading.Event) -> dict:
        if feed.load_mode not in ("full_refresh", "incremental", "snapshot_append", "cdc"):
            raise ValueError(f"Unknown load_mode: {feed.load_mode!r}")

        config_conn = get_config_connection(self._config)
        run_id: int | None = None
        try:
            lock_key = _advisory_key(feed.id)
            cur = config_conn.cursor()
            try:
                cur.execute("SELECT pg_try_advisory_lock(%s)", (lock_key,))
                got = cur.fetchone()[0]
            finally:
                cur.close()

            if not got:
                logger.warning("Feed %s already running -- skipping", feed.name)
                return {"status": "skipped", "reason": "already_running"}

            try:
                run_id = self._insert_run(config_conn, feed, triggered_by)
                config_conn.commit()
                logger.info(
                    "Started run id=%s for feed=%s target=%s mode=%s",
                    run_id, feed.name, feed.target_type, feed.load_mode,
                )

                rows_read, rows_written, new_watermark = self._do_load(
                    feed, cancel, config_conn, run_id
                )

                self._mark_success(config_conn, run_id, feed, rows_read, rows_written, new_watermark)
                config_conn.commit()
                logger.info(
                    "Run %s complete (read=%d written=%d watermark_after=%s)",
                    run_id, rows_read, rows_written, new_watermark,
                )
                return {
                    "status": "success",
                    "run_id": run_id,
                    "rows_read": rows_read,
                    "rows_written": rows_written,
                    "watermark_after": new_watermark,
                }

            except RunCancelled:
                _safe_rollback(config_conn)
                self._mark_cancelled(config_conn, run_id)
                config_conn.commit()
                return {"status": "cancelled", "run_id": run_id}
            except Exception as exc:
                logger.exception("Run failed for feed=%s", feed.name)
                _safe_rollback(config_conn)
                self._mark_failed(config_conn, run_id, str(exc))
                config_conn.commit()
                return {"status": "failed", "run_id": run_id, "error": str(exc)}
            finally:
                _safe_rollback(config_conn)
                cur = config_conn.cursor()
                try:
                    cur.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
                finally:
                    cur.close()
                config_conn.commit()
        finally:
            try:
                config_conn.close()
            except Exception:
                pass

    # --------- the actual load body, sink-driven ---------

    def _do_load(
        self,
        feed: BatchFeed,
        cancel: threading.Event,
        config_conn,
        run_id: int,
    ) -> tuple[int, int, str | None]:
        if not feed.columns:
            raise ValueError(f"Feed {feed.name} has no column mappings")

        # Watermark tracking is source-side and only meaningful for incremental.
        wm_source_col: str | None = None
        wm_value: str | None = None
        if feed.load_mode == "incremental":
            if not feed.watermark_column:
                raise ValueError(f"Feed {feed.name} has load_mode=incremental but no watermark_column")
            wm_source_col = _resolve_watermark_source(feed, feed.watermark_column)
            wm_value = feed.watermark_value

        snapshot_date = _today_in_local_tz() if feed.load_mode == "snapshot_append" else None
        ctx = RunContext(snapshot_date=snapshot_date)

        source_cfg = _config_for_connection(self._connection_client, feed.source_connection_id, self._config)
        target_cfg = _config_for_connection(self._connection_client, feed.target_connection_id, self._config)
        source = SOURCE_REGISTRY.create(feed.source_type, source_cfg)
        sink = SINK_REGISTRY.create(feed.target_type, target_cfg)

        rows_read = 0
        rows_written = 0
        max_wm: object = None

        source.open()
        sink.open()
        sink_started = False
        try:
            sink.begin_run(feed, ctx)
            sink_started = True

            batch_no = 0
            for batch in source.fetch(feed.source_config, wm_source_col, wm_value, feed.batch_size):
                if cancel.is_set():
                    raise RunCancelled()
                batch_no += 1
                rows_read += len(batch)

                if wm_source_col is not None:
                    for row in batch:
                        raw_wm = row.get(wm_source_col)
                        if raw_wm is not None and (max_wm is None or raw_wm > max_wm):
                            max_wm = raw_wm

                mapped = [_map_row(row, feed) for row in batch]
                rows_written += sink.write_batch(feed, ctx, mapped)
                self._update_run_progress(config_conn, run_id, rows_read, rows_written)
                logger.info(
                    "feed=%s batch=%d read=%d written=%d",
                    feed.name, batch_no, rows_read, rows_written,
                )

            sink.commit_run(feed, ctx)

        except Exception:
            if sink_started:
                try:
                    sink.rollback_run(feed, ctx)
                except Exception:
                    logger.warning("sink.rollback_run failed", exc_info=True)
            raise
        finally:
            try:
                source.close()
            except Exception:
                pass
            try:
                sink.close()
            except Exception:
                pass

        return rows_read, rows_written, _stringify_watermark(max_wm)

    # --------- run table writes ---------

    def _insert_run(self, conn, feed: BatchFeed, triggered_by: str) -> int:
        snapshot = _build_snapshot(feed)
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO batch_feed_runs "
                "(feed_id, status, triggered_by, watermark_before, rows_read, rows_written, config_snapshot) "
                "VALUES (%s, %s, %s, %s, 0, 0, %s::jsonb) RETURNING id",
                (feed.id, "running", triggered_by, feed.watermark_value, json.dumps(snapshot)),
            )
            return cur.fetchone()[0]
        finally:
            cur.close()

    def _update_run_progress(self, conn, run_id: int, rows_read: int, rows_written: int) -> None:
        cur = conn.cursor()
        try:
            cur.execute(
                "UPDATE batch_feed_runs SET rows_read=%s, rows_written=%s WHERE id=%s",
                (rows_read, rows_written, run_id),
            )
            conn.commit()
        except Exception:
            logger.warning("Failed to update run progress for run_id=%s", run_id, exc_info=True)
            _safe_rollback(conn)
        finally:
            cur.close()

    def _mark_success(
        self,
        conn,
        run_id: int,
        feed: BatchFeed,
        rows_read: int,
        rows_written: int,
        new_watermark: str | None,
    ) -> None:
        cur = conn.cursor()
        try:
            cur.execute(
                "UPDATE batch_feed_runs SET "
                "  status='success', finished_at=%s, rows_read=%s, rows_written=%s, watermark_after=%s "
                "WHERE id=%s",
                (datetime.now(timezone.utc), rows_read, rows_written, new_watermark, run_id),
            )
            if feed.load_mode == "incremental" and new_watermark is not None:
                cur.execute(
                    "UPDATE batch_feeds SET watermark_value=%s, updated_at=now() WHERE id=%s",
                    (new_watermark, feed.id),
                )
        finally:
            cur.close()

    def _mark_failed(self, conn, run_id: int | None, error: str) -> None:
        if run_id is None:
            return
        cur = conn.cursor()
        try:
            cur.execute(
                "UPDATE batch_feed_runs SET "
                "  status='failed', finished_at=%s, error_message=%s "
                "WHERE id=%s",
                (datetime.now(timezone.utc), error[:8000], run_id),
            )
        finally:
            cur.close()

    def _mark_cancelled(self, conn, run_id: int | None) -> None:
        if run_id is None:
            return
        cur = conn.cursor()
        try:
            cur.execute(
                "UPDATE batch_feed_runs SET "
                "  status='cancelled', finished_at=%s "
                "WHERE id=%s",
                (datetime.now(timezone.utc), run_id),
            )
        finally:
            cur.close()


# --------- helpers ---------


def _config_for_connection(connection_client, conn_id, fallback):
    """Return a ConnConfig for the referenced connection, or `fallback` (the
    global env Config) when no connection id is set. Raise if an id is set but
    cannot be resolved."""
    if not conn_id:
        return fallback
    if connection_client is None:
        raise RuntimeError("connection id set but no connection client configured")
    resolved = connection_client.resolve(conn_id)
    if resolved is None:
        raise RuntimeError(f"could not resolve connection {conn_id!r}")
    return ConnConfig(resolved)


def _map_row(row: dict, feed: BatchFeed) -> dict:
    out: dict = {}
    for c in feed.columns:
        if c.source_column not in row:
            # A mapped column the source doesn't have -- the feed's column list has
            # drifted from the table. Say so here: a plain .get() would hand the sink
            # a None that surfaces much later as an unreadable encoder error
            # ("int() argument must be ... not 'NoneType'") with no column name in it.
            raise RuntimeError(
                f"feed {feed.name!r}: source column {c.source_column!r} is not in the "
                f"source result; re-discover the columns for this feed"
            )
        out[c.target_column] = apply_transform(row[c.source_column], c.transform)
    return out


def _advisory_key(feed_id: str) -> int:
    return zlib.crc32(feed_id.encode("utf-8"))


def _today_in_local_tz() -> date:
    """Snapshot date is the current calendar date in the container's timezone
    (set by the TZ env var, currently America/Chicago). Stored as DATE so
    multiple runs on the same calendar day land on the same partition."""
    import os
    tz_name = os.getenv("TZ") or "UTC"
    try:
        return datetime.now(ZoneInfo(tz_name)).date()
    except Exception:
        return datetime.now(timezone.utc).date()


def _build_snapshot(feed: BatchFeed) -> dict:
    """Capture the resolved feed config the runner is actually using."""
    return {
        "source_type": feed.source_type,
        "source_config": dict(feed.source_config or {}),
        "target_type": feed.target_type,
        "target_config": dict(feed.target_config or {}),
        "target_schema": feed.target_schema,
        "target_table": feed.target_table,
        "load_mode": feed.load_mode,
        "watermark_column": feed.watermark_column,
        "snapshot_date_column": feed.snapshot_date_column,
        "primary_key_columns": list(feed.primary_key_columns or []),
        "schedule_cron": feed.schedule_cron,
        "batch_size": feed.batch_size,
        "auto_create_target": feed.auto_create_target,
        "keep_history": feed.keep_history,
        "retention_months": feed.retention_months,
        "column_count": len(feed.columns),
        "feed_updated_at": feed.updated_at,
    }


def _safe_rollback(conn) -> None:
    """pg8000 does not auto-rollback after a failed statement -- subsequent
    statements get 'in failed transaction block' until rollback is issued."""
    try:
        conn.rollback()
    except Exception:
        pass


def _resolve_watermark_source(feed: BatchFeed, watermark_target: str) -> str:
    for c in feed.columns:
        if c.target_column == watermark_target:
            return c.source_column
    raise ValueError(
        f"Feed {feed.name}: incremental watermark_column {watermark_target!r} is not "
        f"a mapped target column. Add a column mapping whose target is "
        f"{watermark_target!r} (its source must be the DB2 column to watermark on), "
        f"or change the watermark_column to one of the mapped columns."
    )


def _stringify_watermark(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)
