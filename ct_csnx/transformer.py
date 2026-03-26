"""Transforms Debezium CDC change events into normalized CT events."""

import logging
import uuid
from datetime import datetime, timezone

from typing import Protocol

from mapping_loader import CDCMapping, FieldMapping, ComputedField, EventLookup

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


def _evaluate_computed_field(row: dict, cf: ComputedField) -> object:
    """Evaluate a computed field expression with all row columns available.

    The expression can reference any column name directly, e.g.:
      ORIGIN_LOC + ' -> ' + DEST_LOC
      str(WEIGHT_KG) + ' kg'
    """
    try:
        safe_builtins = {"float": float, "int": int, "str": str, "bool": bool, "len": len, "abs": abs, "round": round}
        result = eval(cf.expression, {"__builtins__": safe_builtins}, row)  # noqa: S307
        return result
    except Exception:
        logger.warning("Computed field %r failed: %r with row keys %s", cf.target_field, cf.expression, list(row.keys()))
        return None


class LookupExecutor(Protocol):
    """Interface for executing lookup queries against the source database."""

    def execute_lookup(self, lookup: EventLookup, row: dict) -> dict | None:
        """Query the lookup table using join column values from the CDC row.

        Args:
            lookup: The lookup definition (schema, table, join_columns, field_mappings).
            row: The CDC row data (after or before) to extract join key values from.

        Returns:
            A dict of the lookup row, or None if not found.
        """
        ...


def _apply_lookups(
    row: dict,
    lookups: list[EventLookup],
    ct_event: dict,
    lookup_executor: LookupExecutor | None,
) -> None:
    """Execute lookups and merge results into the CT event."""
    if not lookups or not lookup_executor:
        return

    for lookup in lookups:
        try:
            lookup_row = lookup_executor.execute_lookup(lookup, row)
            if not lookup_row:
                logger.debug("Lookup returned no results: %s.%s", lookup.lookup_schema, lookup.lookup_table)
                continue

            for fm in lookup.field_mappings:
                value = lookup_row.get(fm.lookup_column)
                ct_event[fm.target_field] = _apply_transform(value, fm.transform)

        except Exception:
            logger.warning(
                "Lookup failed: %s.%s",
                lookup.lookup_schema, lookup.lookup_table,
                exc_info=True,
            )


def transform_event(
    debezium_event: dict,
    mapping: CDCMapping,
    lookup_executor: LookupExecutor | None = None,
) -> dict | None:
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

    # For UPDATE: check if any of the required change_columns actually changed
    if operation == "UPDATE" and mapping.change_columns:
        before = debezium_event.get("before", {})
        after = debezium_event.get("after", {})
        changed = any(
            before.get(col) != after.get(col)
            for col in mapping.change_columns
        )
        if not changed:
            logger.debug(
                "Skipping UPDATE -- none of %s changed (mapping=%s)",
                mapping.change_columns, mapping.id,
            )
            return None

    # Apply row filter -- evaluate expression against row data
    if mapping.row_filter:
        try:
            safe_builtins = {"float": float, "int": int, "str": str, "bool": bool, "len": len, "abs": abs, "round": round, "in": lambda v, seq: v in seq}
            result = eval(mapping.row_filter, {"__builtins__": safe_builtins}, row)  # noqa: S307
            if not result:
                logger.debug("Row filter excluded event: %r (mapping=%s)", mapping.row_filter, mapping.id)
                return None
        except Exception:
            logger.warning("Row filter evaluation failed: %r (mapping=%s), skipping event", mapping.row_filter, mapping.id)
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

    # Apply computed fields (expressions over row columns)
    for cf in mapping.computed_fields:
        ct_event[cf.target_field] = _evaluate_computed_field(row, cf)

    # Execute lookups to enrich from related tables
    _apply_lookups(row, mapping.lookups, ct_event, lookup_executor)

    # Carry over Debezium timestamp if available
    source_meta = debezium_event.get("source", {})
    ts_ms = debezium_event.get("ts_ms") or source_meta.get("ts_ms")
    if ts_ms:
        ct_event["timestamp"] = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat()

    return ct_event


def transform_debezium_message(
    debezium_event: dict,
    mappings: list[CDCMapping],
    lookup_executor: LookupExecutor | None = None,
) -> list[dict]:
    """Transform a Debezium event using all matching mappings.

    Returns a list of CT events (one per matching mapping; usually one).
    """
    results = []
    for mapping in mappings:
        ct_event = transform_event(debezium_event, mapping, lookup_executor)
        if ct_event is not None:
            results.append(ct_event)
    return results
