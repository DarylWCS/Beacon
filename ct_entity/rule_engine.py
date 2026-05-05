"""Pure rule engine: resolve sources, coerce values, apply update operations.

No I/O. Inputs are plain dicts and dataclasses; outputs are plain dicts.
This makes the core logic exhaustively unit-testable."""

import logging
from typing import Any

logger = logging.getLogger(__name__)


def nested_get(obj: dict, path: str) -> Any:
    """Resolve a dotted path against a nested dict. Returns None on any miss."""
    parts = path.split(".")
    cur: Any = obj
    for p in parts:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
        if cur is None:
            return None
    return cur


class SourceResolutionError(Exception):
    """Raised when a rule's source cannot be resolved against the event."""


def resolve_source(source, event: dict) -> Any:
    """Resolve a ColumnRuleSource against an event dict. Returns the raw value
    (no type coercion). Raises SourceResolutionError if the value is missing."""
    kind = source.kind
    if kind == "literal":
        return source.value
    if kind == "event_field":
        if not source.field:
            raise SourceResolutionError("event_field source has no field path")
        v = nested_get(event, source.field)
        if v is None:
            raise SourceResolutionError(f"event_field '{source.field}' not present in event")
        return v
    if kind == "event_timestamp":
        v = event.get("timestamp")
        if v is None:
            raise SourceResolutionError("event_timestamp not present in event")
        return v
    raise SourceResolutionError(f"unknown source kind: {kind!r}")


from datetime import datetime
from decimal import Decimal, InvalidOperation


class TypeCoercionError(Exception):
    """Raised when a value cannot be coerced to the declared column type."""


def coerce_value(value: Any, column_type: str) -> Any:
    """Coerce a raw resolved value to the column's declared type.

    Numeric types: integer and decimal — decimal is returned as a *string* so
    that downstream JSON storage preserves precision.
    Timestamp: returned as an ISO 8601 string in UTC.
    Boolean: coerces "true"/"false"/"1"/"0" strings as well as native bools/ints.
    """
    if column_type == "string":
        return str(value)

    if column_type == "integer":
        try:
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, int):
                return value
            return int(str(value))
        except (ValueError, TypeError) as e:
            raise TypeCoercionError(f"cannot coerce {value!r} to integer: {e}") from e

    if column_type == "decimal":
        try:
            d = Decimal(str(value))
            return str(d)
        except (InvalidOperation, ValueError, TypeError) as e:
            raise TypeCoercionError(f"cannot coerce {value!r} to decimal: {e}") from e

    if column_type == "timestamp":
        try:
            s = str(value)
            # Normalise trailing "Z" to "+00:00" for fromisoformat (Py 3.11+ handles Z natively, but be safe)
            normalised = s.replace("Z", "+00:00") if s.endswith("Z") else s
            dt = datetime.fromisoformat(normalised)
            return dt.isoformat()
        except (ValueError, TypeError) as e:
            raise TypeCoercionError(f"cannot coerce {value!r} to timestamp: {e}") from e

    if column_type == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            v = value.strip().lower()
            if v in ("true", "1", "yes", "y"):
                return True
            if v in ("false", "0", "no", "n"):
                return False
            raise TypeCoercionError(f"cannot coerce {value!r} to boolean")
        raise TypeCoercionError(f"cannot coerce {value!r} (type {type(value).__name__}) to boolean")

    raise TypeCoercionError(f"unknown column type: {column_type!r}")


def apply_op(data: dict, column_name: str, op: str, value: Any, column_type: str) -> dict:
    """Apply one update op to a copy of `data` and return the new dict.

    `value` is assumed to already be type-coerced. `column_type` is needed only
    for `increment` (decimal arithmetic) and to interpret stored decimals.
    """
    new_data = dict(data)
    current = new_data.get(column_name)

    if op == "set":
        new_data[column_name] = value
        return new_data

    if op == "set_first":
        if current is None:
            new_data[column_name] = value
        return new_data

    if op == "increment":
        if column_type == "decimal":
            cur_d = Decimal(str(current)) if current is not None else Decimal(0)
            inc_d = Decimal(str(value))
            new_data[column_name] = str(cur_d + inc_d)
        else:
            cur_i = int(current) if current is not None else 0
            inc_i = int(value)
            new_data[column_name] = cur_i + inc_i
        return new_data

    if op == "max":
        if current is None or value > current:
            new_data[column_name] = value
        return new_data

    if op == "min":
        if current is None or value < current:
            new_data[column_name] = value
        return new_data

    raise ValueError(f"unknown op: {op!r}")


def compose_entity_key(event: dict, paths: list, separator: str) -> str | None:
    """Resolve a list of dotted paths against `event` and join the resolved
    components with `separator` to form the composite entity key.

    Returns None if `paths` is empty, or if any path resolves to None or empty
    string — partial keys give ambiguous identity, so we treat them as missing.
    Components are coerced to str() for the join."""
    if not paths:
        return None
    parts: list[str] = []
    for p in paths:
        v = nested_get(event, p)
        if v is None:
            return None
        s = str(v)
        if s == "":
            return None
        parts.append(s)
    return separator.join(parts)


def apply_rules_to_data(
    current_data: dict,
    event: dict,
    rules: list,  # list of tuples: (column_name, ColumnRule)
    columns_by_name: dict,  # dict[str, EntityColumn]
) -> dict:
    """Apply all rules for one event to one entity's data dict.

    Returns a new dict (does not mutate `current_data`). Individual rules that
    fail (missing source, type coercion error) are logged and skipped; other
    rules on the same event still apply."""
    new_data = dict(current_data)
    for column_name, rule in rules:
        column = columns_by_name.get(column_name)
        if column is None:
            logger.warning("Rule references unknown column %r; skipping", column_name)
            continue
        try:
            raw = resolve_source(rule.source, event)
        except SourceResolutionError as e:
            logger.debug("Skipping rule for %r: %s", column_name, e)
            continue
        try:
            value = coerce_value(raw, column.type)
        except TypeCoercionError as e:
            logger.warning("Skipping rule for %r: %s", column_name, e)
            continue
        try:
            new_data = apply_op(new_data, column_name, rule.op, value, column.type)
        except ValueError as e:
            logger.warning("Skipping rule for %r: %s", column_name, e)
            continue
    return new_data
