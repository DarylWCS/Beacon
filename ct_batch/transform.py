"""Per-column value transforms.

Mirrors ct_csnx/transformer.py — same expression language so users have one
mental model across CDC and batch feeds. Expression sees `value` in scope.
"""

import logging

logger = logging.getLogger(__name__)


_SAFE_BUILTINS = {
    "float": float, "int": int, "str": str, "bool": bool,
    "len": len, "abs": abs, "round": round,
}


def apply_transform(value: object, transform: str | None) -> object:
    if transform is None or value is None:
        return value
    try:
        return eval(transform, {"__builtins__": _SAFE_BUILTINS}, {"value": value})  # noqa: S307
    except Exception:
        logger.warning("Transform failed: %r on value %r, returning original", transform, value)
        return value
