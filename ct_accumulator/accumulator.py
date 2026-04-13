"""Accumulator value storage -- table creation and upsert logic."""

import json
import logging

logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS accumulator_values (
    id SERIAL PRIMARY KEY,
    accumulator_id TEXT NOT NULL,
    group_key JSONB NOT NULL DEFAULT '{}',
    value DOUBLE PRECISION NOT NULL DEFAULT 0,
    count BIGINT NOT NULL DEFAULT 0,
    distinct_values JSONB DEFAULT '[]',
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (accumulator_id, group_key)
);
"""

CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_accval_accumulator_id ON accumulator_values (accumulator_id);"


def ensure_table(conn):
    """Create the accumulator_values table if it doesn't exist."""
    cursor = conn.cursor()
    cursor.execute(CREATE_TABLE_SQL)
    cursor.execute(CREATE_INDEX_SQL)
    conn.commit()
    cursor.close()
    logger.info("Accumulator values table ready")


def _build_group_key(event_data: dict, group_by: list[str]) -> str:
    """Build a JSON group key from the event data and group_by fields."""
    if not group_by:
        return "{}"
    key = {dim: event_data.get(dim) for dim in group_by}
    return json.dumps(key, sort_keys=True)


def upsert_accumulator(conn, accumulator_id: str, acc_type: str, value: float, group_key: str):
    """Upsert an accumulator value based on the accumulator type."""
    cursor = conn.cursor()

    if acc_type == "COUNT":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, 1, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = accumulator_values.value + 1,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key),
        )

    elif acc_type == "SUM":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = accumulator_values.value + EXCLUDED.value,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "AVG":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = accumulator_values.value + EXCLUDED.value,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "MIN":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = LEAST(accumulator_values.value, EXCLUDED.value),
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "MAX":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = GREATEST(accumulator_values.value, EXCLUDED.value),
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "LAST":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = EXCLUDED.value,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "DISTINCT":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, distinct_values, updated_at)
               VALUES (%s, %s::jsonb, 1, 1, %s::jsonb, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = CASE
                       WHEN NOT (accumulator_values.distinct_values @> %s::jsonb)
                       THEN accumulator_values.value + 1
                       ELSE accumulator_values.value
                   END,
                   count = accumulator_values.count + 1,
                   distinct_values = CASE
                       WHEN NOT (accumulator_values.distinct_values @> %s::jsonb)
                       THEN accumulator_values.distinct_values || %s::jsonb
                       ELSE accumulator_values.distinct_values
                   END,
                   updated_at = NOW()""",
            (
                accumulator_id, group_key,
                json.dumps([value]),
                json.dumps([value]),
                json.dumps([value]),
                json.dumps([value]),
            ),
        )

    conn.commit()
    cursor.close()


def process_event(conn, event_data: dict, accumulator_id: str, acc_type: str, field_name: str, group_by: list[str]):
    """Process a single event for one accumulator: extract value, build group key, upsert."""
    group_key = _build_group_key(event_data, group_by)

    if acc_type == "COUNT":
        upsert_accumulator(conn, accumulator_id, acc_type, 0, group_key)
        return

    raw_value = event_data.get(field_name)
    if raw_value is None:
        logger.debug("Field '%s' not found in event data for accumulator '%s'", field_name, accumulator_id)
        return

    try:
        value = float(raw_value)
    except (ValueError, TypeError):
        if acc_type == "DISTINCT":
            value = raw_value
        else:
            logger.warning("Cannot convert field '%s' value %r to float for accumulator '%s'", field_name, raw_value, accumulator_id)
            return

    upsert_accumulator(conn, accumulator_id, acc_type, value, group_key)
