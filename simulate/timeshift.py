"""Timestamp parsing, global shift computation, and ISO8601-Z formatting."""
from datetime import datetime, timedelta, timezone

import pandas as pd


def parse_ts(value: str | None) -> datetime | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        ts = pd.to_datetime(value, utc=True)
    except (ValueError, TypeError, pd.errors.ParserError):
        return None
    if ts is None or pd.isna(ts):
        return None
    return ts.to_pydatetime()


def compute_shift(timestamps: list[datetime], now: datetime) -> timedelta:
    if not timestamps:
        raise ValueError("compute_shift requires at least one timestamp")
    return now - max(timestamps)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
