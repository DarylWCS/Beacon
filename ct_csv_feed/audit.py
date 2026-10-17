"""Audit-sourced feeds: the CSnx audit tables (SCWA_*) as a change stream.

Design: docs/superpowers/specs/2026-10-17-pallet-end-of-day-snapshots-design.md

An audit row is the table's row plus AUDIT_ACTION (I, UB, UA, D), AUDIT_DATE and
AUDIT_TIME (Johannesburg wall-clock, to the second) and AUDIT_ID (a DB2 identity:
unique, increasing, shared with other audit tables, so it has gaps). Files are not in
AUDIT_ID order, so nothing here relies on file order: every change carries its own
version, and the replica writers keep the latest whatever order messages arrive in.

Rules, per key in AUDIT_ID order:

* I -> insert, UA -> update, D -> delete (the row as it was). A UB publishes nothing,
  except a UB that is the key's last row with nothing after it: CSnx removes a pushed
  pallet without auditing a delete, leaving only its before-image, so that UB is a
  delete at its own time (checked against the 15 Oct snapshot: those pallets are gone).
* The state at the start of the window (`T0`, a second before the earliest row) comes
  from each key's earliest row: I -> it did not exist yet; UB or D -> that image; no
  rows at all -> the snapshot's row (the key did not change in the window).

Versions: commitseq = CSV_BAND | (epoch_seconds << 40) | AUDIT_ID. It rises with every
change, even within a second, stays in the CSV band, and the T0 seed (AUDIT_ID 0) sorts
before every replayed change. <t>_current is ReplacingMergeTree(_commitseq, is_deleted),
so the version alone decides; a tie would pick an arbitrary row, hence AUDIT_ID in it.

Pure apart from reading files: the service publishes, and the tests drive these
functions with small CSVs.
"""
from __future__ import annotations

import bisect
import csv
import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable, Iterator
from zoneinfo import ZoneInfo

from reader import CSVReadError, coerce_row, open_text, validate_header
from sequence import CSV_BAND, UINT128_MAX, to_hex

logger = logging.getLogger(__name__)

ACTIONS = ("I", "UB", "UA", "D")
# AUDIT_ID is a DB2 INTEGER: < 2**31, so it fits below the seconds in the version.
ID_BITS = 40


@dataclass(frozen=True)
class AuditSpec:
    """source_config.audit: which file holds the audit rows, and its bookkeeping columns."""
    file: str
    id_col: str = "AUDIT_ID"
    action_col: str = "AUDIT_ACTION"
    date_col: str = "AUDIT_DATE"
    time_col: str = "AUDIT_TIME"
    timezone: str = "Africa/Johannesburg"

    @property
    def columns(self) -> tuple[str, ...]:
        return (self.id_col, self.action_col, self.date_col, self.time_col)


def parse_audit_spec(cfg: dict | None) -> AuditSpec | None:
    if not cfg:
        return None
    if not str(cfg.get("file") or "").strip():
        raise ValueError("source_config.audit needs a file")
    return AuditSpec(
        file=str(cfg["file"]).strip(),
        id_col=cfg.get("id") or "AUDIT_ID",
        action_col=cfg.get("action") or "AUDIT_ACTION",
        date_col=cfg.get("date") or "AUDIT_DATE",
        time_col=cfg.get("time") or "AUDIT_TIME",
        timezone=cfg.get("timezone") or "Africa/Johannesburg",
    )


def trim_row(row: dict) -> dict:
    """Right-trim CHAR padding from every text value (source_config.trim_char)."""
    return {k: v.rstrip(" ") if isinstance(v, str) else v for k, v in row.items()}


@dataclass(frozen=True)
class AuditEvent:
    aid: int
    action: str
    ts: datetime          # UTC
    row: dict             # the feed's source columns only, nulls coerced, trimmed if asked


def read_events(path: str, spec: AuditSpec, columns: Iterable[str], *, delimiter: str = ",",
                encoding: str = "utf-8-sig", null_token: str = "", trim: bool = False,
                after_id: int = 0) -> Iterator[AuditEvent]:
    """Stream the audit file as events, rows at or below `after_id` skipped (the
    watermark of the previous pull: a pull may overlap the one before)."""
    columns = list(columns)
    tz = ZoneInfo(spec.timezone)
    with open_text(path, encoding) as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        validate_header(reader.fieldnames, columns + list(spec.columns), path)
        for lineno, raw in enumerate(reader, start=2):
            if None in raw or any(v is None for v in raw.values()):
                raise CSVReadError(f"{path}: line {lineno} has a different number of fields than the header")
            try:
                aid = int(raw[spec.id_col])
            except ValueError:
                raise CSVReadError(f"{path}: line {lineno}: {spec.id_col} {raw[spec.id_col]!r} is not a number") from None
            if aid <= after_id:
                continue
            action = raw[spec.action_col].strip()
            if action not in ACTIONS:
                raise CSVReadError(f"{path}: line {lineno}: unknown {spec.action_col} {action!r}")
            try:
                local = datetime.strptime(f"{raw[spec.date_col].strip()} {raw[spec.time_col].strip()}",
                                          "%Y-%m-%d %H:%M:%S")
            except ValueError:
                raise CSVReadError(f"{path}: line {lineno}: bad {spec.date_col}/{spec.time_col} "
                                   f"{raw[spec.date_col]!r} {raw[spec.time_col]!r}") from None
            row = coerce_row(raw, null_token)
            row = {c: row[c] for c in columns}
            yield AuditEvent(aid, action, local.replace(tzinfo=tz).astimezone(timezone.utc),
                             trim_row(row) if trim else row)


def key_of(row: dict, pk: Iterable[str]) -> tuple:
    return tuple(row[c] for c in pk)


def audit_commitseq(ts: datetime, aid: int) -> int:
    secs = int(ts.astimezone(timezone.utc).timestamp())
    if not 0 <= aid < (1 << ID_BITS):
        raise ValueError(f"AUDIT_ID {aid} does not fit {ID_BITS} bits")
    if secs <= 0:
        raise ValueError(f"audit time {ts!r} is at or before the epoch")
    seq = CSV_BAND | (secs << ID_BITS) | aid
    if seq > UINT128_MAX:
        raise ValueError(f"commitseq {seq} does not fit UInt128")
    return seq


# -- pass 1: what each key did in the window ---------------------------------------


@dataclass
class KeyTrack:
    first_aid: int
    first_action: str
    first_row: dict | None      # the before-image when the earliest row is a UB or a D
    last_aid: int
    last_action: str


def summarize(events: Iterable[AuditEvent], pk: Iterable[str]) -> tuple[dict[tuple, KeyTrack], datetime | None, int]:
    """Per key: its earliest row (and that row's image, when it is a before-image) and
    its last row. Also the earliest time and the highest AUDIT_ID. One row image per key
    at most, so memory follows the number of keys, not the size of the file."""
    pk = list(pk)
    tracks: dict[tuple, KeyTrack] = {}
    first_ts: datetime | None = None
    max_aid = 0
    for e in events:
        k = key_of(e.row, pk)
        t = tracks.get(k)
        before = e.row if e.action in ("UB", "D") else None
        if t is None:
            tracks[k] = KeyTrack(e.aid, e.action, before, e.aid, e.action)
        else:
            if e.aid < t.first_aid:
                t.first_aid, t.first_action, t.first_row = e.aid, e.action, before
            if e.aid > t.last_aid:
                t.last_aid, t.last_action = e.aid, e.action
        if first_ts is None or e.ts < first_ts:
            first_ts = e.ts
        max_aid = max(max_aid, e.aid)
    return tracks, first_ts, max_aid


def window_start(first_ts: datetime) -> datetime:
    """T0: a second before the earliest audit row, so the seed is older than every change."""
    return first_ts - timedelta(seconds=1)


def start_state(tracks: dict[tuple, KeyTrack], snapshot_rows: Iterable[dict], pk: Iterable[str]
                ) -> Iterator[tuple[tuple, dict]]:
    """Every key that existed at T0, with its row then: from the earliest before-image
    for keys with audit rows, from the snapshot for keys without any."""
    pk = list(pk)
    for row in snapshot_rows:
        k = key_of(row, pk)
        if k not in tracks:
            yield k, row
    for k, t in tracks.items():
        if t.first_action in ("UB", "D") and t.first_row is not None:
            yield k, t.first_row


# -- pass 2: the changes to publish ----------------------------------------------------


@dataclass(frozen=True)
class AuditChange:
    op: str               # I | U | D
    row: dict
    ts: datetime
    commitseq: int


def changes(events: Iterable[AuditEvent], tracks: dict[tuple, KeyTrack], pk: Iterable[str]) -> Iterator[AuditChange]:
    """I -> I, UA -> U, D -> D; a UB only when it is its key's last row (a delete)."""
    pk = list(pk)
    for e in events:
        if e.action == "UB":
            t = tracks.get(key_of(e.row, pk))
            if t is None or t.last_aid != e.aid:
                continue
            op = "D"
        else:
            op = {"I": "I", "UA": "U", "D": "D"}[e.action]
        yield AuditChange(op, e.row, e.ts, audit_commitseq(e.ts, e.aid))


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def build_message(feed_id: str, schema: str, table: str, op: str, row: dict, commitseq: int,
                  intentseq: int, commit_ts: datetime, captured_at: datetime) -> dict:
    """The ct.replica envelope, as publisher.build_message writes it, with the change's
    own version and time instead of one per load."""
    return {"feed_id": feed_id, "schema": schema, "table": table, "op": op,
            "commitseq": to_hex(commitseq), "intentseq": to_hex(intentseq),
            "commit_ts": iso_z(commit_ts), "captured_at": iso_z(captured_at), "row": row}


def seed_messages(feed_id: str, schema: str, table: str, rows: Iterable[tuple[tuple, dict]],
                  t0: datetime, captured_at: datetime) -> Iterator[dict]:
    seq = audit_commitseq(t0, 0)
    for ordinal, (_, row) in enumerate(rows):
        yield build_message(feed_id, schema, table, "I", row, seq, ordinal, t0, captured_at)


def change_messages(feed_id: str, schema: str, table: str, chs: Iterable[AuditChange],
                    captured_at: datetime) -> Iterator[dict]:
    for c in chs:
        yield build_message(feed_id, schema, table, c.op, c.row, c.commitseq, 0, c.ts, captured_at)


# -- the watermark -----------------------------------------------------------------------


@dataclass
class AuditState:
    last_audit_id: int
    t0: str
    loaded_at: str
    pulls: list[dict] = field(default_factory=list)

    @classmethod
    def read(cls, path: str) -> "AuditState | None":
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
        except FileNotFoundError:
            return None
        return cls(int(d["last_audit_id"]), d["t0"], d["loaded_at"], d.get("pulls", []))

    def write(self, path: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.__dict__, fh, indent=2)
        os.replace(tmp, path)


# -- reconcile: the derived state as of a moment against a snapshot ------------------------


def row_hash(row: dict) -> bytes:
    return hashlib.blake2b(json.dumps(row, sort_keys=True, default=str).encode(), digest_size=12).digest()


@dataclass
class Timeline:
    """One key's states through the window: (epoch second, state after it), where the
    state is the row's hash or None (gone). `seed` is the state at T0."""
    seed: bytes | None
    times: list[int] = field(default_factory=list)
    states: list[bytes | None] = field(default_factory=list)

    def at(self, epoch: int) -> bytes | None:
        i = bisect.bisect_left(self.times, epoch)        # changes strictly before `epoch`
        return self.seed if i == 0 else self.states[i - 1]


def timelines(events: Iterable[AuditEvent], pk: Iterable[str]) -> dict[tuple, Timeline]:
    """Every key's states, by the same rules as `changes` and `start_state`."""
    pk = list(pk)
    per_key: dict[tuple, list[tuple[int, int, str, bytes]]] = {}
    for e in events:
        per_key.setdefault(key_of(e.row, pk), []).append(
            (e.aid, int(e.ts.timestamp()), e.action, row_hash(e.row)))
    out: dict[tuple, Timeline] = {}
    for k, evs in per_key.items():
        evs.sort()
        first = evs[0]
        tl = Timeline(seed=first[3] if first[2] in ("UB", "D") else None)
        for i, (_, secs, action, h) in enumerate(evs):
            if action == "UB":
                if i != len(evs) - 1:
                    continue
                state = None                  # a UB nothing follows: the key has gone
            else:
                state = None if action == "D" else h
            tl.times.append(secs)
            tl.states.append(state)
        out[k] = tl
    return out


@dataclass
class Reconcile:
    at: datetime
    compared: int = 0
    matched: int = 0
    missing: list[tuple] = field(default_factory=list)      # in the snapshot, not in the derived state
    extra: list[tuple] = field(default_factory=list)        # derived, not in the snapshot
    different: list[tuple] = field(default_factory=list)    # both, with different values
    # When searched for: the first and last candidate times that did equally well.
    window: tuple[datetime, datetime] | None = None

    @property
    def differences(self) -> int:
        return len(self.missing) + len(self.extra) + len(self.different)

    def summary(self) -> str:
        when = (f"best between {iso_z(self.window[0])} and {iso_z(self.window[1])}"
                if self.window and self.window[0] != self.window[1] else f"as of {iso_z(self.at)}")
        return (f"{when}: {self.compared:,} keys, {self.matched:,} match, "
                f"{len(self.missing):,} missing, {len(self.extra):,} extra, {len(self.different):,} different")


def reconcile(tls: dict[tuple, Timeline], snapshot: dict[tuple, bytes], at: datetime,
              covered: set | None = None, facility_of=lambda k: None) -> Reconcile:
    """Compare the derived state at `at` with a snapshot taken then. Only keys with audit
    rows can differ (the others are seeded from this very snapshot). `covered`: the
    facilities the snapshot holds; keys elsewhere are not compared."""
    r = Reconcile(at)
    epoch = int(at.timestamp())
    for k, tl in tls.items():
        if covered is not None and facility_of(k) not in covered:
            continue
        r.compared += 1
        derived, snap = tl.at(epoch), snapshot.get(k)
        if derived == snap:
            r.matched += 1
        elif derived is None:
            r.missing.append(k)
        elif snap is None:
            r.extra.append(k)
        else:
            r.different.append(k)
    return r


def best_reconcile(tls: dict[tuple, Timeline], snapshot: dict[tuple, bytes], candidates: Iterable[datetime],
                   covered: set | None = None, facility_of=lambda k: None) -> Reconcile:
    """The candidate extract time with the fewest differences: when the snapshot's
    extract time is not known, the moment it was taken is where the derived state and
    the snapshot agree best."""
    best, ties = None, []
    for at in candidates:
        r = reconcile(tls, snapshot, at, covered, facility_of)
        if best is None or r.differences < best.differences:
            best, ties = r, [at]
        elif r.differences == best.differences:
            ties.append(at)
    if best is not None:
        best.window = (min(ties), max(ties))
    return best
