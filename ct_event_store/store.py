"""Event storage -- creates table and inserts events."""

import json
import logging

logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id SERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    event_type TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
"""

CREATE_INDEXES_SQL = [
    "CREATE INDEX IF NOT EXISTS idx_events_event_type ON events (event_type);",
    "CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events (timestamp);",
]

INSERT_SQL = """
INSERT INTO events (event_id, event_type, timestamp, data)
VALUES (%s, %s, %s, %s)
ON CONFLICT (event_id) DO NOTHING;
"""


def ensure_table(conn):
    """Create the events table and indexes if they don't exist."""
    cursor = conn.cursor()
    cursor.execute(CREATE_TABLE_SQL)
    for idx_sql in CREATE_INDEXES_SQL:
        cursor.execute(idx_sql)
    conn.commit()
    cursor.close()
    logger.info("Events table ready")


def insert_event(conn, event: dict):
    """Insert a single event into the events table."""
    cursor = conn.cursor()
    cursor.execute(
        INSERT_SQL,
        (
            event["event_id"],
            event["event_type"],
            event["timestamp"],
            json.dumps(event),
        ),
    )
    conn.commit()
    cursor.close()
