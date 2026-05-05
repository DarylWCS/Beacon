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
