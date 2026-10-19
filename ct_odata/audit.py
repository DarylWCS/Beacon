"""Async audit batcher: requests append dicts; a daemon thread flushes to the
api_audit_log ClickHouse table. Audit failure never fails a request — rows are
dropped (and counted) if ClickHouse is unavailable.

Copied from ct_query/audit.py: both services write the same table through the query
connection, so COLUMNS and AUDIT_DDL must stay identical (tests/test_audit.py checks).
ct-odata's rows carry endpoint /odata/v1/<set> and auth_method basic or api_key."""

import logging
import threading
from datetime import datetime, timezone

import requests

logger = logging.getLogger(__name__)

COLUMNS = ["timestamp", "client_id", "client_name", "auth_method", "endpoint",
           "dataset", "query_text", "params", "rows_returned", "bytes_sent",
           "duration_ms", "status", "error_class", "source_ip"]

AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS {db}.api_audit_log (
    timestamp DateTime64(3),
    client_id String,
    client_name LowCardinality(String),
    auth_method LowCardinality(String),
    endpoint LowCardinality(String),
    dataset String,
    query_text String,
    params String,
    rows_returned UInt64,
    bytes_sent UInt64,
    duration_ms UInt32,
    status UInt16,
    error_class LowCardinality(String),
    source_ip String
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(timestamp)
ORDER BY (timestamp)
"""


class AuditBuffer:
    def __init__(self, cfg, ch):
        self._cfg = cfg
        self._ch = ch
        self._lock = threading.Lock()
        self._pending: list[dict] = []
        self._dropped = 0
        self._flushed = 0
        self._last_used: dict[str, str] = {}

    def record(self, entry: dict) -> None:
        entry.setdefault("timestamp", datetime.now(timezone.utc))
        with self._lock:
            self._pending.append(entry)
            if entry.get("client_id"):
                self._last_used[entry["client_id"]] = (
                    entry["timestamp"].isoformat()
                    if hasattr(entry["timestamp"], "isoformat") else str(entry["timestamp"]))

    def flush(self) -> None:
        with self._lock:
            batch, self._pending = self._pending, []
        if not batch:
            return
        rows = [[e.get(c, "" if c not in
                       ("rows_returned", "bytes_sent", "duration_ms", "status") else 0)
                 for c in COLUMNS] for e in batch]
        try:
            self._ch.insert("api_audit_log", rows, column_names=COLUMNS)
            self._flushed += len(rows)
        except Exception:
            self._dropped += len(rows)
            logger.warning("Audit flush failed; dropped %d rows", len(rows), exc_info=True)

    def report_last_used(self) -> None:
        with self._lock:
            payload, self._last_used = self._last_used, {}
        if not payload:
            return
        url = f"{self._cfg.ct_api_url.rstrip('/')}/api-clients/last-used"
        try:
            requests.post(url, json=payload,
                          headers={"X-Internal-Token": self._cfg.internal_token}, timeout=10)
        except Exception:
            logger.warning("last-used report failed", exc_info=True)

    def stats(self) -> dict:
        with self._lock:
            return {"pending": len(self._pending), "dropped": self._dropped,
                    "flushed": self._flushed}

    def ensure_table(self) -> None:
        try:
            self._ch.command(AUDIT_DDL.format(db=self._ch.database))
        except Exception:
            logger.warning("Could not create api_audit_log table", exc_info=True)

    def start(self) -> None:
        self.ensure_table()
        def loop():
            import time
            while True:
                time.sleep(self._cfg.audit_flush_interval_s)
                self.flush()
                self.report_last_used()
        threading.Thread(target=loop, daemon=True, name="audit-buffer").start()
