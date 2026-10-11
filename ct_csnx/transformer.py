"""Transforms Debezium CDC change events into normalized business events."""

import logging
import uuid
from datetime import datetime, timezone

from typing import Protocol

from mapping_loader import CDCMapping, FieldMapping, ComputedField, EventLookup

logger = logging.getLogger(__name__)

# The tenant this capture deployment serves: one DB2 per tenant, and the same value the
# replica writers and ct-batch stamp on replica rows. Every business event carries it.
DEFAULT_TENANT_ID = 1

# Debezium operation codes -> our operation names
DEBEZIUM_OPS = {
    "c": "INSERT",
    "u": "UPDATE",
    "d": "DELETE",
    "r": "INSERT",  # snapshot read = initial load
}


def _apply_transform(value: object, transform: str | None) -> object:
    """Apply a simple field-level transform expression."""
    if transform is None or value is None:
        return value

    try:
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


def _evaluate_computed_field(row: dict, cf: ComputedField, before: dict, after: dict) -> object:
    """Evaluate a computed field expression with row columns, before, and after available."""
    try:
        safe_builtins = {"float": float, "int": int, "str": str, "bool": bool, "len": len, "abs": abs, "round": round}
        context = dict(row)
        context["before"] = before
        context["after"] = after
        result = eval(cf.expression, {"__builtins__": safe_builtins}, context)  # noqa: S307
        return result
    except Exception:
        logger.warning("Computed field %r failed: %r with row keys %s", cf.target_field, cf.expression, list(row.keys()))
        return None


class LookupExecutor(Protocol):
    """Interface for executing lookup queries against the source database."""

    def execute_lookup(self, lookup: EventLookup, row: dict) -> dict | None:
        ...


def _apply_lookups(
    row: dict,
    lookups: list[EventLookup],
    data: dict,
    lookup_executor: LookupExecutor | None,
) -> None:
    """Execute lookups and merge results into the data dict."""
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
                data[fm.target_field] = _apply_transform(value, fm.transform)

        except Exception:
            logger.warning(
                "Lookup failed: %s.%s",
                lookup.lookup_schema, lookup.lookup_table,
                exc_info=True,
            )


def _check_trigger(
    mapping: CDCMapping,
    operation: str,
    before: dict | None,
    after: dict | None,
) -> bool:
    """Check whether the mapping's trigger condition is satisfied.

    Returns True if the event should fire, False to skip.
    Mappings without a trigger_field always pass (backward compatible).
    """
    if not mapping.trigger_field:
        return True

    field = mapping.trigger_field

    if operation == "INSERT":
        # For INSERTs, only trigger_to matters (there is no before value)
        new_val = (after or {}).get(field)
        if mapping.trigger_to is not None and str(new_val) != mapping.trigger_to:
            return False
        return True

    if operation == "DELETE":
        # For DELETEs, only trigger_from matters (there is no after value)
        old_val = (before or {}).get(field)
        if mapping.trigger_from is not None and str(old_val) != mapping.trigger_from:
            return False
        return True

    # UPDATE: check both from and to
    old_val = (before or {}).get(field)
    new_val = (after or {}).get(field)

    # Verify the field actually changed (avoid firing on no-op updates)
    if str(old_val) == str(new_val):
        return False

    if mapping.trigger_from is not None and str(old_val) != mapping.trigger_from:
        return False
    if mapping.trigger_to is not None and str(new_val) != mapping.trigger_to:
        return False

    return True


# Fixed namespace for CT business-event ids. Do not change: ids must stay stable across releases.
_EVENT_ID_NS = uuid.UUID("6f1c3a2e-4b9d-4c1e-9a7f-2d8e5b0c1a3f")


def deterministic_event_id(mapping_id: str, cd: dict | None) -> str:
    """Same CD row through the same mapping -> same event_id.

    Offsets are persisted and advanced only after publish, so a crash in between
    re-emits a batch. Downstream ReplacingMergeTree(event_id) tables collapse the
    replay only if the id is a function of the source row rather than a fresh uuid4.
    `cd` is absent for events that did not come from a CD row (e.g. the simulator),
    which keep a random id.
    """
    if not cd:
        return str(uuid.uuid4())
    key = f"{mapping_id}:{cd.get('schema')}.{cd.get('table')}:{cd.get('commitseq')}:{cd.get('intentseq')}"
    return str(uuid.uuid5(_EVENT_ID_NS, key))


def company_code_of(row: dict, data: dict) -> str:
    """The event's company: a `company_code` the mapping or a lookup produced, else the
    source row's CPY_CD (DB2 column names are upper case), else '' for a table that
    has no company. CHAR padding is stripped so '01  ' and '01' are one company."""
    value = data.get("company_code")
    if value is None:
        value = next((v for k, v in row.items() if k.upper() == "CPY_CD"), None)
    return "" if value is None else str(value).strip()


def transform_event(
    debezium_event: dict,
    mapping: CDCMapping,
    lookup_executor: LookupExecutor | None = None,
    tenant_id: int = DEFAULT_TENANT_ID,
) -> dict | None:
    """Transform a single Debezium change event into a business event.

    Returns a normalized business event dict, or None if the event should be skipped.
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

    # Check trigger condition
    before_row = debezium_event.get("before") or {}
    after_row = debezium_event.get("after") or {}
    if not _check_trigger(mapping, operation, before_row, after_row):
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

    # Build the business event
    event: dict = {
        "event_type": mapping.event_type,
        "event_id": deterministic_event_id(mapping.id, debezium_event.get("cd")),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": f"{mapping.source_schema.lower()}.{mapping.source_table.lower()}",
    }

    # Build data payload
    data: dict = {}

    # Apply field mappings
    for fm in mapping.field_mappings:
        data[fm.target_field] = _map_field(row, fm)

    # Apply computed fields (expressions over row columns)
    for cf in mapping.computed_fields:
        data[cf.target_field] = _evaluate_computed_field(row, cf, before_row, after_row)

    # Execute lookups to enrich from related tables
    _apply_lookups(row, mapping.lookups, data, lookup_executor)

    event["data"] = data
    # Platform fields beside `source`, not in `data`: every event type has them, and
    # ct-writer stores them as fixed columns whatever fields the type defines.
    event["tenant_id"] = int(tenant_id)
    event["company_code"] = company_code_of(row, data)

    # Use Debezium timestamp if available
    source_meta = debezium_event.get("source", {})
    ts_ms = debezium_event.get("ts_ms") or source_meta.get("ts_ms")
    if ts_ms:
        event["timestamp"] = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat()

    return event


def transform_debezium_message(
    debezium_event: dict,
    mappings: list[CDCMapping],
    lookup_executor: LookupExecutor | None = None,
    tenant_id: int = DEFAULT_TENANT_ID,
) -> list[dict]:
    """Transform a Debezium event using all matching mappings.

    Returns a list of business events (one per matching mapping that fires).
    """
    results = []
    for mapping in mappings:
        event = transform_event(debezium_event, mapping, lookup_executor, tenant_id)
        if event is not None:
            results.append(event)
    return results
