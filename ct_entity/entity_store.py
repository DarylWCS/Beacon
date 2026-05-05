"""Postgres operations for the entities runtime table.

Two responsibilities:
  - ensure_table: create `entities` if it doesn't exist (run once at startup)
  - update_entity: read-modify-write under a row lock for one event
"""

import json
import logging

logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS entities (
    tracker_id  VARCHAR(50) NOT NULL,
    entity_key  VARCHAR(200) NOT NULL,
    data        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tracker_id, entity_key)
);
"""

CREATE_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS entities_updated_at_idx ON entities (updated_at);"
)


def ensure_table(conn) -> None:
    cursor = conn.cursor()
    cursor.execute(CREATE_TABLE_SQL)
    cursor.execute(CREATE_INDEX_SQL)
    conn.commit()
    cursor.close()
    logger.info("entities table ready")


def update_entity(
    conn,
    tracker_id: str,
    entity_key: str,
    apply_fn,  # callable(current_data: dict) -> dict
) -> None:
    """Atomically read the entity row (creating it if missing), apply `apply_fn`
    to compute the new `data`, and write it back. Uses a single transaction with
    SELECT ... FOR UPDATE to serialise concurrent writers per entity row."""
    cursor = conn.cursor()
    try:
        # Ensure the row exists so SELECT FOR UPDATE can lock it.
        cursor.execute(
            "INSERT INTO entities (tracker_id, entity_key, data) "
            "VALUES (%s, %s, '{}'::jsonb) ON CONFLICT DO NOTHING",
            (tracker_id, entity_key),
        )

        cursor.execute(
            "SELECT data FROM entities WHERE tracker_id = %s AND entity_key = %s FOR UPDATE",
            (tracker_id, entity_key),
        )
        row = cursor.fetchone()
        # pg8000 returns the JSONB column as a Python dict already.
        current_data = row[0] if row and row[0] is not None else {}

        new_data = apply_fn(current_data)

        cursor.execute(
            "UPDATE entities SET data = %s::jsonb, updated_at = now() "
            "WHERE tracker_id = %s AND entity_key = %s",
            (json.dumps(new_data), tracker_id, entity_key),
        )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
