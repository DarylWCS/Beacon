"""Run lifecycle for one batch feed execution.

Flow:
  1. Acquire pg advisory lock on the feed (skip if already running).
  2. Insert batch_feed_runs row (status='running').
  3. Open Source, optionally create target, build staging table.
  4. Stream batches from source -> apply transforms -> bulk insert into staging.
  5. Atomic swap: truncate target, insert from staging, drop staging.
  6. Update run row (success/failed) and feed.watermark_value on success.

Cancellation is cooperative: the runner checks self._cancel between batches.
"""

import json
import logging
import threading
import time
import zlib
from datetime import datetime, timezone

from db import get_config_connection, get_data_connection
from ddl import (
    create_staging_table,
    create_target_table,
    insert_rows,
    swap_staging_into_target,
    table_exists,
    upsert_rows,
)
from feed_loader import BatchFeed
from sources import REGISTRY
from transform import apply_transform

logger = logging.getLogger(__name__)


class RunCancelled(Exception):
    pass


class FeedRunner:
    def __init__(self, config) -> None:
        self._config = config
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
        if feed.load_mode not in ("full_refresh", "incremental"):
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
                logger.info("Started run id=%s for feed=%s mode=%s", run_id, feed.name, feed.load_mode)

                if feed.load_mode == "full_refresh":
                    rows_read, rows_written = self._do_full_refresh(feed, cancel, config_conn, run_id)
                    new_watermark: str | None = None
                else:
                    rows_read, rows_written, new_watermark = self._do_incremental(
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

    # --------- full-refresh body ---------

    def _do_full_refresh(
        self,
        feed: BatchFeed,
        cancel: threading.Event,
        config_conn,
        run_id: int,
    ) -> tuple[int, int]:
        if not feed.columns:
            raise ValueError(f"Feed {feed.name} has no column mappings")

        source = REGISTRY.create(feed.source_type, self._config)
        source.open()

        data_conn = get_data_connection(self._config)
        rows_read = 0
        rows_written = 0
        staging_name = f"{feed.target_table}__stg"

        try:
            if feed.auto_create_target and not table_exists(data_conn, feed.target_schema, feed.target_table):
                create_target_table(data_conn, feed.target_schema, feed.target_table, feed.columns)
                data_conn.commit()

            create_staging_table(data_conn, feed.target_schema, feed.target_table, staging_name, feed.columns)
            data_conn.commit()

            batch_no = 0
            for batch in source.fetch(feed.source_config, None, None, feed.batch_size):
                if cancel.is_set():
                    raise RunCancelled()
                batch_no += 1
                rows_read += len(batch)
                mapped = [_map_row(row, feed) for row in batch]
                rows_written += insert_rows(data_conn, feed.target_schema, staging_name, feed.columns, mapped)
                data_conn.commit()
                self._update_run_progress(config_conn, run_id, rows_read, rows_written)
                logger.info("feed=%s batch=%d read=%d written=%d", feed.name, batch_no, rows_read, rows_written)

            swap_staging_into_target(data_conn, feed.target_schema, feed.target_table, staging_name)

        finally:
            try:
                source.close()
            except Exception:
                pass
            try:
                data_conn.close()
            except Exception:
                pass

        return rows_read, rows_written

    # --------- incremental body ---------

    def _do_incremental(
        self,
        feed: BatchFeed,
        cancel: threading.Event,
        config_conn,
        run_id: int,
    ) -> tuple[int, int, str | None]:
        if not feed.columns:
            raise ValueError(f"Feed {feed.name} has no column mappings")
        if not feed.watermark_column:
            raise ValueError(f"Feed {feed.name} has load_mode=incremental but no watermark_column")
        if not feed.primary_key_columns:
            raise ValueError(
                f"Feed {feed.name} has load_mode=incremental but no primary_key_columns "
                "(required for ON CONFLICT upsert)"
            )

        # Find the source column whose target maps to the watermark target.
        # We want max(watermark_target_value) across loaded rows. Simpler: track
        # max of the *source* column matching watermark_column when present;
        # otherwise the target column with the same name.
        wm_col = feed.watermark_column
        wm_source_col = _resolve_watermark_source(feed, wm_col)

        source = REGISTRY.create(feed.source_type, self._config)
        source.open()

        data_conn = get_data_connection(self._config)
        rows_read = 0
        rows_written = 0
        max_wm: object = None

        try:
            if feed.auto_create_target and not table_exists(data_conn, feed.target_schema, feed.target_table):
                create_target_table(data_conn, feed.target_schema, feed.target_table, feed.columns)
                data_conn.commit()

            for batch in source.fetch(
                feed.source_config,
                wm_source_col,
                feed.watermark_value,
                feed.batch_size,
            ):
                if cancel.is_set():
                    raise RunCancelled()
                rows_read += len(batch)
                for row in batch:
                    raw_wm = row.get(wm_source_col)
                    if raw_wm is not None and (max_wm is None or raw_wm > max_wm):
                        max_wm = raw_wm

                mapped = [_map_row(row, feed) for row in batch]
                rows_written += upsert_rows(
                    data_conn,
                    feed.target_schema,
                    feed.target_table,
                    feed.columns,
                    feed.primary_key_columns,
                    mapped,
                )
                data_conn.commit()
                self._update_run_progress(config_conn, run_id, rows_read, rows_written)
                logger.info("feed=%s read=%d written=%d", feed.name, rows_read, rows_written)

        finally:
            try:
                source.close()
            except Exception:
                pass
            try:
                data_conn.close()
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
        """Per-batch progress write so the UI's auto-refreshing run history
        shows live numbers rather than 0/0 until completion."""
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
            # Incremental: advance the feed's watermark only if a higher value was seen.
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


def _map_row(row: dict, feed: BatchFeed) -> dict:
    out: dict = {}
    for c in feed.columns:
        raw = row.get(c.source_column)
        out[c.target_column] = apply_transform(raw, c.transform)
    return out


def _advisory_key(feed_id: str) -> int:
    # crc32 fits in int64 trivially and is stable across processes
    return zlib.crc32(feed_id.encode("utf-8"))


def _build_snapshot(feed: BatchFeed) -> dict:
    """Capture the resolved feed config the runner is actually using.

    Stored in batch_feed_runs.config_snapshot so the run-history UI can show
    "this run targeted public.location" -- self-diagnoses stale-cache or
    mid-edit issues without needing to grep logs.
    """
    return {
        "source_type": feed.source_type,
        "source_config": dict(feed.source_config or {}),
        "target_schema": feed.target_schema,
        "target_table": feed.target_table,
        "load_mode": feed.load_mode,
        "watermark_column": feed.watermark_column,
        "primary_key_columns": list(feed.primary_key_columns or []),
        "schedule_cron": feed.schedule_cron,
        "batch_size": feed.batch_size,
        "auto_create_target": feed.auto_create_target,
        "column_count": len(feed.columns),
        "feed_updated_at": feed.updated_at,
    }


def _safe_rollback(conn) -> None:
    """pg8000 does not auto-rollback after a failed statement -- subsequent
    statements get 'in failed transaction block' until rollback is issued.
    """
    try:
        conn.rollback()
    except Exception:
        pass


def _resolve_watermark_source(feed: BatchFeed, watermark_target: str) -> str:
    """Map the target watermark column back to its source column.

    Falls through to the watermark column name itself if it isn't in the column
    list (operators may pick a source column that isn't being persisted).
    """
    for c in feed.columns:
        if c.target_column == watermark_target:
            return c.source_column
    return watermark_target


def _stringify_watermark(value: object) -> str | None:
    """Serialize a watermark to its persisted text form.

    datetime objects use ISO-8601; everything else uses str().
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)
