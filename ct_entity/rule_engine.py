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
