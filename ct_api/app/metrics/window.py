"""Pure duration parsing and window/series-shaping helpers. No I/O."""

import re
from datetime import datetime, timedelta

_DURATION_RE = re.compile(r"^(\d+)([smhdw])$")
_UNIT = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


class WindowError(ValueError):
    """Raised for unparseable or inconsistent window/bucket inputs."""


def parse_duration(s: str) -> timedelta:
    m = _DURATION_RE.match(s or "")
    if not m:
        raise WindowError(f"invalid duration: {s!r}")
    qty, unit = int(m.group(1)), m.group(2)
    return timedelta(**{_UNIT[unit]: qty})


def bucket_count(window: timedelta, bucket: timedelta) -> int:
    w, b = int(window.total_seconds()), int(bucket.total_seconds())
    if b <= 0:
        raise WindowError("bucket must be positive")
    if w <= 0 or w % b != 0:
        raise WindowError("window must be a positive integer multiple of bucket")
    return w // b


def window_bounds(now: datetime, window: timedelta) -> tuple[datetime, datetime, datetime]:
    cur_start = now - window
    prev_start = now - 2 * window
    return prev_start, cur_start, now


def to_spark(rows: list[tuple], n: int) -> list[float]:
    vals = [float(r[1]) if len(r) > 1 and r[1] is not None else 0.0 for r in rows]
    if len(vals) >= n:
        return vals[-n:]
    return [0.0] * (n - len(vals)) + vals


def pct_change(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or prev == 0:
        return None
    return round((cur - prev) / prev * 100, 1)


def first_scalar(rows: list[tuple], default: float = 0.0) -> float:
    if rows and rows[0] and rows[0][0] is not None:
        return float(rows[0][0])
    return default


def to_labels(rows: list[tuple], n: int) -> list[str]:
    labels = [r[0].isoformat() if hasattr(r[0], "isoformat") else str(r[0]) for r in rows]
    if len(labels) >= n:
        return labels[-n:]
    return [""] * (n - len(labels)) + labels
