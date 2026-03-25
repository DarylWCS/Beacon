"""Transforms Debezium CDC change events into normalized CT events."""

import logging
import uuid
from datetime import datetime, timezone

from mapping_loader import CDCMapping, FieldMapping

logger = logging.getLogger(__name__)

# Debezium operation codes -> our operation names
DEBEZIUM_OPS = {
    "c": "INSERT",
    "u": "UPDATE",
    "d": "DELETE",
    "r": "INSERT",  # snapshot read = initial load
}


def _apply_transform(value: object, transform: str | None) -> object:
    """Apply a simple field-level transform expression.

    Supported transforms:
      - float(value), int(value)
      - value == 'Y', value == 'N'
      - value.lower(), value.upper(), value.strip()
      - value or 'default'

    Uses a restricted eval with only 'value' in scope.
    """
    if transform is None or value is None:
        return value

    try:
        # Restricted evaluation -- only 'value' and safe builtins are accessible
        safe_builtins = {"float": float, "int": int, "str": str, "bool": bool, "len": len, "abs": abs, "round": round}
        result = eval(transform, {"__builtins__": safe_builtins}, {"value": value})  # noqa: S307
        return result
    except Exception:
        logger.warning("Transform failed: %r on value %r, returning original", transform, value)
        return value


def _map_field(row: dict, fm: FieldMapping) -> object:
    """Extract a column value from the row and apply the transform."""
    value = row.get(fm.source_column)
    return _apply_transform(value, fm.transform)


def transform_event(debezium_event: dict, mapping: CDCMapping) -> dict | None:
    """Transform a single Debezium change event into a CT event.

    Args:
        debezium_event: The full Debezium envelope (with before, after, source, op, etc.)
        mapping: The CDC mapping to apply.

    Returns:
        A normalized CT event dict, or None if the event should be skipped.
    """
    op_code = debezium_event.get("op", "")
    operation = DEBEZIUM_OPS.get(op_code)
    if not operation:
        logger.debug("Unknown Debezium op code: %r", op_code)
        return None

    # For DELETE, use 'before'; for INSERT/UPDATE, use 'after'
    if operation == "DELETE":
        row = debezium_event.get("before")
    else:
        row = debezium_event.get("after")

    if not row:
        logger.debug("No row data for op=%s", operation)
        return None

    # Build the normalized event
    ct_event: dict = {
        "event_type": mapping.event_type,
        "event_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": {
            "schema": mapping.source_schema,
            "table": mapping.source_table,
            "operation": operation,
            "cdc_mapping_id": mapping.id,
        },
    }

    # Apply field mappings
    for fm in mapping.field_mappings:
        ct_event[fm.target_field] = _map_field(row, fm)

    # Carry over Debezium timestamp if available
    source_meta = debezium_event.get("source", {})
    ts_ms = debezium_event.get("ts_ms") or source_meta.get("ts_ms")
    if ts_ms:
        ct_event["timestamp"] = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat()

    return ct_event


def transform_debezium_message(debezium_event: dict, mappings: list[CDCMapping]) -> list[dict]:
    """Transform a Debezium event using all matching mappings.

    Returns a list of CT events (one per matching mapping; usually one).
    """
    results = []
    for mapping in mappings:
        ct_event = transform_event(debezium_event, mapping)
        if ct_event is not None:
            results.append(ct_event)
    return results
