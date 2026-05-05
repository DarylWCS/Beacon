"""One-shot backfill of historical events from Postgres ct_events.events into
Snowflake events. Idempotent — safe to re-run; MERGE skips rows already present.

Usage (from repo root, with Cloud SQL proxy running on :5555 and .env loaded):

    python scripts/backfill_events_to_snowflake.py --batch 1000

The script reads the same env vars the worker uses (SNOWFLAKE_*, plus
DB_PASSWORD for Postgres) so configure them in .env before running.
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import pg8000.dbapi as pg

# Reuse the Snowflake sink so the MERGE stays in one place.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ct_event_store"))
from config import Config  # noqa: E402
from sinks.snowflake import SnowflakeSink  # noqa: E402


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
)
logger = logging.getLogger("backfill")


def _connect_postgres_via_proxy():
    """Connect to ct_events through the Cloud SQL Auth Proxy on localhost:5555."""
    password = os.getenv("DB_PASSWORD") or ""
    if not password:
        raise SystemExit("DB_PASSWORD must be set in env (.env or shell)")
    return pg.connect(
        host="localhost",
        port=5555,
        user=os.getenv("DB_USER", "csnx"),
        password=password,
        database=os.getenv("DB_NAME", "ct_events"),
    )


def _fetch_chunk(pg_conn, last_id: int, limit: int) -> list[dict]:
    """Fetch one chunk of events newer than `last_id`. Returns a list of event
    dicts shaped exactly like a worker-processed event."""
    cursor = pg_conn.cursor()
    try:
        cursor.execute(
            """
            SELECT id, event_id, event_type, timestamp, source, data
            FROM events
            WHERE id > %s
            ORDER BY id
            LIMIT %s
            """,
            (last_id, limit),
        )
        rows = cursor.fetchall()
    finally:
        cursor.close()

    events: list[dict] = []
    for row_id, event_id, event_type, ts, source, data_json in rows:
        # data_json may already be a dict (pg8000 returns JSONB as Python objects)
        # or a string depending on driver version. Normalise to dict.
        if isinstance(data_json, str):
            data = json.loads(data_json)
        else:
            data = data_json or {}
        events.append({
            "_pk": row_id,                               # internal: tracks pagination
            "event_id": event_id,
            "event_type": event_type,
            # Convert timestamptz to ISO 8601 string (Snowflake parses on MERGE)
            "timestamp": ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
            "source": source,
            "data": data,
        })
    return events


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--batch", type=int, default=1000,
                    help="rows per fetch+MERGE batch (default 1000)")
    ap.add_argument("--start-after-id", type=int, default=0,
                    help="resume from this Postgres `id` (exclusive); default 0 = beginning")
    args = ap.parse_args()

    config = Config()
    if config.event_sink.lower() != "snowflake":
        logger.warning("EVENT_SINK is %r; backfill always writes to Snowflake regardless",
                       config.event_sink)

    sink = SnowflakeSink(config)
    sink.ensure_ready()

    pg_conn = _connect_postgres_via_proxy()

    last_id = args.start_after_id
    total_merged = 0
    try:
        while True:
            chunk = _fetch_chunk(pg_conn, last_id, args.batch)
            if not chunk:
                break
            # Strip internal _pk before passing to sink
            events_to_merge = [{k: v for k, v in e.items() if k != "_pk"} for e in chunk]
            sink.write_batch(events_to_merge)
            total_merged += len(chunk)
            last_id = chunk[-1]["_pk"]
            logger.info("Merged %d rows (last_id=%d, total=%d)",
                        len(chunk), last_id, total_merged)
    finally:
        try:
            pg_conn.close()
        except Exception:
            pass
        sink.close()

    logger.info("Backfill complete: %d rows merged", total_merged)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
