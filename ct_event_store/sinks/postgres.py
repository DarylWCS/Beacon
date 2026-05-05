"""PostgresSink — Cloud SQL persistence for events. Repackaged from the
legacy db.py + store.py and extended with a top-level `source` column."""

import json
import logging
from google.cloud.sql.connector import Connector

logger = logging.getLogger(__name__)


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id SERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    event_type TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    source TEXT,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
"""

_ALTER_ADD_SOURCE_SQL = (
    "ALTER TABLE events ADD COLUMN IF NOT EXISTS source TEXT;"
)

_CREATE_INDEX_TYPE_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_events_event_type ON events (event_type);"
)
_CREATE_INDEX_TS_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events (timestamp);"
)


class PostgresSink:
    """Cloud SQL Postgres sink. One persistent connection, batched INSERTs
    with ON CONFLICT DO NOTHING for idempotency."""

    _connector: Connector | None = None

    def __init__(self, config):
        self._config = config
        self._conn = self._connect()

    def _connect(self):
        if PostgresSink._connector is None:
            PostgresSink._connector = Connector()
        return PostgresSink._connector.connect(
            self._config.cloud_sql_instance,
            "pg8000",
            user=self._config.db_user,
            password=self._config.db_password,
            db=self._config.db_name,
        )

    def ensure_ready(self) -> None:
        cursor = self._conn.cursor()
        try:
            cursor.execute(_CREATE_TABLE_SQL)
            cursor.execute(_ALTER_ADD_SOURCE_SQL)
            cursor.execute(_CREATE_INDEX_TYPE_SQL)
            cursor.execute(_CREATE_INDEX_TS_SQL)
            self._conn.commit()
            logger.info("Events table ready (Postgres)")
        finally:
            cursor.close()

    def write_batch(self, events: list[dict]) -> None:
        if not events:
            return
        cursor = self._conn.cursor()
        try:
            row_placeholders = ",".join("(%s, %s, %s, %s, %s)" for _ in events)
            sql = (
                "INSERT INTO events (event_id, event_type, timestamp, source, data) "
                f"VALUES {row_placeholders} "
                "ON CONFLICT (event_id) DO NOTHING"
            )
            params: list = []
            for e in events:
                params.extend([
                    e["event_id"],
                    e["event_type"],
                    e["timestamp"],
                    e.get("source"),
                    json.dumps(e),
                ])
            cursor.execute(sql, params)
            self._conn.commit()
        except Exception:
            try:
                self._conn.rollback()
            except Exception:
                pass
            raise
        finally:
            cursor.close()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    @classmethod
    def close_global_connector(cls) -> None:
        if cls._connector is not None:
            try:
                cls._connector.close()
            except Exception:
                pass
            cls._connector = None
