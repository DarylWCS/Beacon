"""ClickHouseSink — ClickHouse Cloud persistence for events.

Connects via clickhouse-connect over HTTPS. Idempotent on event_id via
ReplacingMergeTree(ingested_at): duplicates collapse on background merge.
"""

import json
import logging
import os

import clickhouse_connect

logger = logging.getLogger(__name__)


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {db}.events (
    event_id     String,
    event_type   LowCardinality(String),
    timestamp    DateTime64(3),
    source       LowCardinality(Nullable(String)),
    tenant_id    UInt16 DEFAULT 1,
    company_code LowCardinality(String) DEFAULT '',
    data         String,
    ingested_at  DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(timestamp)
ORDER BY (event_type, timestamp, event_id)
""".strip()

# A table created before tenant and company were stamped on events (2026-10-11) gets
# them here; the defaults fill its existing rows, all of which are tenant 1.
_ADD_PLATFORM_COLUMNS_SQL = (
    "ALTER TABLE {db}.events ADD COLUMN IF NOT EXISTS tenant_id UInt16 DEFAULT 1 AFTER source",
    "ALTER TABLE {db}.events ADD COLUMN IF NOT EXISTS company_code "
    "LowCardinality(String) DEFAULT '' AFTER tenant_id",
)

# An event that predates the stamp (still in the stream after an upgrade).
_DEFAULT_TENANT_ID = int(os.getenv("TENANT_ID", "1"))


class ClickHouseSink:
    """ClickHouse sink. Idempotency relies on ReplacingMergeTree merge."""

    def __init__(self, config):
        self._config = config
        self._database = config.clickhouse_database
        self._client = self._connect()

    def _connect(self):
        cfg = self._config
        if not cfg.clickhouse_host:
            raise RuntimeError("CLICKHOUSE_HOST is not set")
        if not cfg.clickhouse_user:
            raise RuntimeError("CLICKHOUSE_USER is not set")
        if not cfg.clickhouse_password:
            raise RuntimeError("CLICKHOUSE_PASSWORD is not set")
        logger.info(
            "Connecting to ClickHouse host=%s db=%s user=%s secure=%s",
            cfg.clickhouse_host, cfg.clickhouse_database, cfg.clickhouse_user, cfg.clickhouse_secure,
        )
        return clickhouse_connect.get_client(
            host=cfg.clickhouse_host,
            port=cfg.clickhouse_port,
            username=cfg.clickhouse_user,
            password=cfg.clickhouse_password,
            database=cfg.clickhouse_database,
            secure=cfg.clickhouse_secure,
        )

    def ensure_ready(self) -> None:
        self._client.command(f"CREATE DATABASE IF NOT EXISTS {self._database}")
        self._client.command(_CREATE_TABLE_SQL.format(db=self._database))
        for sql in _ADD_PLATFORM_COLUMNS_SQL:
            self._client.command(sql.format(db=self._database))
        logger.info("Events table ready (ClickHouse)")

    def write_batch(self, events: list[dict]) -> None:
        if not events:
            return
        rows = [
            (
                e["event_id"],
                e["event_type"],
                e["timestamp"],
                e.get("source"),
                int(e["tenant_id"]) if e.get("tenant_id") is not None else _DEFAULT_TENANT_ID,
                str(e.get("company_code") or "").strip(),
                json.dumps(e),
            )
            for e in events
        ]
        self._client.insert(
            "events",
            rows,
            column_names=["event_id", "event_type", "timestamp", "source",
                          "tenant_id", "company_code", "data"],
        )

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
