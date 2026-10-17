"""Durations, buckets and the time windows GET /values reads. No I/O.

Everything here works in tenant-local wall-clock as naive datetimes, the same frame the
kv_ views store `bucket` in (plan A1). A fixed bucket is aligned to 1970-01-01 00:00,
which is exactly what ClickHouse's toStartOfInterval does on a zone-less DateTime, so a
bucket computed here and one computed there always agree. Weeks start on Monday
(toStartOfWeek(x, 1), dv_calendar.week_start_date); months on the 1st.

Windows (decision D8, review R3): the current window ends at the end of the bucket that
contains "now", so a live card includes the bucket in progress. The previous window
runs to the same elapsed point, so "vs previous" compares like with like. The elapsed
time is floored to the minute, which keeps the bound stable for a minute and lets the
query cache answer repeated board loads (C3).

A Beacon board's Date variable moves "now" back to the end of an earlier day (anchor()).
Such a window is complete, so it compares with the whole previous window.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.metrics.definition import DETAIL_SECONDS

_DURATION_RE = re.compile(r"^(\d+)([smhdwM])$")
_UNIT = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
_EPOCH = datetime(1970, 1, 1)


class WindowError(ValueError):
    """Raised for unparseable or inconsistent window/bucket inputs."""


# ------------------------------------------------------------------ durations

def parse_duration(s: str) -> timedelta:
    """A fixed-length duration. Months have no fixed length; use parse_span for them."""
    m = _DURATION_RE.match(s or "")
    if not m:
        raise WindowError(f"invalid duration: {s!r}")
    qty, unit = int(m.group(1)), m.group(2)
    if unit == "M":
        raise WindowError("a month is not a fixed duration")
    return timedelta(**{_UNIT[unit]: qty})


@dataclass(frozen=True)
class Span:
    """A window length: a fixed timedelta, or a whole number of calendar months."""
    text: str
    months: int = 0
    fixed: timedelta = timedelta(0)


def parse_span(s: str) -> Span:
    m = _DURATION_RE.match(s or "")
    if not m or int(m.group(1)) <= 0:
        raise WindowError(f"invalid duration: {s!r}")
    if m.group(2) == "M":
        return Span(s, months=int(m.group(1)))
    return Span(s, fixed=parse_duration(s))


@dataclass(frozen=True)
class Bucket:
    """A series bucket: fixed seconds, or a calendar week or month."""
    text: str
    kind: str                 # 'fixed' | 'week' | 'month'
    seconds: int = 0          # fixed only


def parse_bucket(s: str) -> Bucket:
    m = _DURATION_RE.match(s or "")
    if not m or int(m.group(1)) <= 0:
        raise WindowError(f"invalid bucket: {s!r}")
    qty, unit = int(m.group(1)), m.group(2)
    if unit in ("w", "M"):
        if qty != 1:
            raise WindowError(f"calendar buckets are 1w or 1M, not {s}")
        return Bucket(s, "week" if unit == "w" else "month")
    return Bucket(s, "fixed", int(parse_duration(s).total_seconds()))


def bucket_count(window, bucket) -> int:
    """How many buckets fit the window. Accepts the old (timedelta, timedelta) form too."""
    if isinstance(window, timedelta) and isinstance(bucket, timedelta):
        w, b = int(window.total_seconds()), int(bucket.total_seconds())
        if b <= 0:
            raise WindowError("bucket must be positive")
        if w <= 0 or w % b != 0:
            raise WindowError("window must be a positive integer multiple of bucket")
        return w // b
    if bucket.kind == "month":
        if not window.months:
            raise WindowError("a monthly bucket needs a window in months, e.g. 12M")
        return window.months
    if window.months:
        raise WindowError("a window in months needs a monthly bucket (1M)")
    w = int(window.fixed.total_seconds())
    if bucket.kind == "week":
        if w <= 0 or w % (7 * 86400):
            raise WindowError("a weekly bucket needs a window of whole weeks, e.g. 12w or 84d")
        return w // (7 * 86400)
    return bucket_count(window.fixed, timedelta(seconds=bucket.seconds))


def check_grain(bucket: Bucket, detail_level: str) -> None:
    """A card cannot be finer than the measure it reads."""
    if bucket.kind == "fixed" and bucket.seconds % DETAIL_SECONDS[detail_level]:
        raise WindowError(f"bucket {bucket.text} is finer than the measure's detail level {detail_level}")


# ------------------------------------------------------------------ calendar arithmetic

def local_now(tz: str) -> datetime:
    return datetime.now(ZoneInfo(tz)).replace(tzinfo=None, microsecond=0)


def add_months(dt: datetime, n: int) -> datetime:
    y, m = divmod(dt.month - 1 + n, 12)
    year, month = dt.year + y, m + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def bucket_floor(dt: datetime, bucket: Bucket) -> datetime:
    if bucket.kind == "week":
        d = dt - timedelta(days=dt.weekday())
        return d.replace(hour=0, minute=0, second=0, microsecond=0)
    if bucket.kind == "month":
        return dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    secs = int((dt - _EPOCH).total_seconds())
    return _EPOCH + timedelta(seconds=secs - secs % bucket.seconds)


def bucket_add(dt: datetime, bucket: Bucket, n: int = 1) -> datetime:
    if bucket.kind == "week":
        return dt + timedelta(days=7 * n)
    if bucket.kind == "month":
        return add_months(dt, n)
    return dt + timedelta(seconds=bucket.seconds * n)


def span_back(dt: datetime, span: Span) -> datetime:
    return add_months(dt, -span.months) if span.months else dt - span.fixed


def floor_to_minute(td: timedelta) -> timedelta:
    return timedelta(seconds=int(td.total_seconds()) // 60 * 60)


@dataclass(frozen=True)
class Bounds:
    prev_start: datetime
    prev_end: datetime
    cur_start: datetime
    cur_end: datetime
    partial: bool
    elapsed: timedelta


def anchor(now_local: datetime, as_of: date | None) -> tuple[datetime, bool]:
    """(the "now" a window ends at, whether that window is complete). `as_of` is a
    board's Date: a past day ends its windows at that day's last instant; today, a
    future day or none is live."""
    if as_of is None or as_of >= now_local.date():
        return now_local, False
    return datetime.combine(as_of, time.max), True


def window_bounds(now_local: datetime, window: Span, bucket: Bucket,
                  complete: bool = False) -> Bounds:
    """D8: the current window ends at the end of the bucket containing now; the previous
    window covers the same number of buckets before it, cut at the same elapsed point.
    An anchored window (`complete`, see anchor) stops at the end of that day: whole for
    buckets up to a day; a week or month bucket stays aligned but is cut there, and is
    then the bucket in progress, compared to the same point of the previous window."""
    cur_end = bucket_add(bucket_floor(now_local, bucket), bucket)
    cur_start = span_back(cur_end, window)
    prev_start = span_back(cur_start, window)
    if complete:
        day_end = datetime.combine(now_local.date() + timedelta(days=1), time())
        end = min(cur_end, day_end)
        return Bounds(prev_start=prev_start, prev_end=prev_start + (end - cur_start),
                      cur_start=cur_start, cur_end=end, partial=end < cur_end,
                      elapsed=end - cur_start)
    elapsed = floor_to_minute(now_local - cur_start)
    return Bounds(prev_start=prev_start, prev_end=prev_start + elapsed, cur_start=cur_start,
                  cur_end=cur_end, partial=now_local < cur_end, elapsed=elapsed)


def last_year_bounds(b: Bounds) -> tuple[datetime, datetime]:
    """The same wall-clock dates a year earlier, to the same elapsed point."""
    ly_start = add_months(b.cur_start, -12)
    return ly_start, ly_start + b.elapsed


# ------------------------------------------------------------------ series shaping

def to_spark(rows: list[tuple], n: int) -> list[float]:
    vals = [float(r[1]) if len(r) > 1 and r[1] is not None else 0.0 for r in rows]
    if len(vals) >= n:
        return vals[-n:]
    return [0.0] * (n - len(vals)) + vals


def to_has_data(rows: list[tuple], n: int) -> list[bool]:
    """Whether each bucket had source rows, aligned like to_spark. A row without the count
    column (an older query shape) counts as data."""
    vals = [bool(r[2]) if len(r) > 2 else True for r in rows]
    if len(vals) >= n:
        return vals[-n:]
    return [False] * (n - len(vals)) + vals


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
