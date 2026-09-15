"""Decode ct.replica entries and map source rows onto a feed's target columns. No I/O."""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from loader import Feed

logger = logging.getLogger(__name__)

VALID_OPS = {"I", "U", "D"}


@dataclass
class ReplicaRow:
    feed_id: str
    op: str
    commitseq: int          # IBMSNAP_COMMITSEQ as an integer (fits UInt128)
    intentseq: int
    commit_ts: datetime     # UTC, when DB2 committed (IBMSNAP_UOW.IBMSNAP_LOGMARKER)
    captured_at: datetime   # UTC, when the poller read the CD row
    row: dict               # source column name -> JSON value

    @property
    def seq(self) -> tuple[int, int]:
        return (self.commitseq, self.intentseq)


def decode(payload: dict) -> ReplicaRow | None:
    """Parse one stream entry's fields. Returns None for anything malformed."""
    raw = payload.get("data")
    if not raw:
        return None
    try:
        m = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(m, dict):
        return None
    try:
        op = str(m["op"]).strip().upper()
        if op not in VALID_OPS:
            return None
        row = m["row"]
        if not isinstance(row, dict):
            return None
        captured_at = _parse_ts(m.get("captured_at"))
        # Entries published before the UOW join, and rows whose UOW record was already
        # pruned, carry no commit_ts. Poll time is the only thing left to partition by.
        commit_ts = _parse_ts(m["commit_ts"]) if m.get("commit_ts") else captured_at
        return ReplicaRow(
            feed_id=str(m["feed_id"]),
            op=op,
            commitseq=int(m["commitseq"], 16),
            intentseq=int(m["intentseq"], 16),
            commit_ts=commit_ts,
            captured_at=captured_at,
            row=row,
        )
    except (KeyError, TypeError, ValueError):
        return None


def _parse_ts(value) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# --- value transforms: same expression language as ct_batch/transform.py ----------------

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


def map_row(feed: Feed, r: ReplicaRow) -> dict:
    """Source row -> {target_column: value} in the feed's column order."""
    return {c.target_column: apply_transform(r.row.get(c.source_column), c.transform) for c in feed.columns}


def ch_datetime(dt: datetime) -> str:
    """UTC 'YYYY-MM-DD HH:MM:SS.mmm' -- the form ClickHouse parses for DateTime64(3) without settings."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond // 1000:03d}"
