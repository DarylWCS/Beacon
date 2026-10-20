"""Truing up an audit-sourced feed against a full snapshot.

Design: docs/superpowers/specs/2026-10-17-pallet-end-of-day-snapshots-design.md (D16).

The audit tables do not see everything. Checked with the 19 Oct pull (the first full
snapshot of all four facilities): CSnx builds customer pallets at picking (inventory
status C, transactions SCWCSLA / RFMERGE) and despatches them to SCWT_SHIPPED_PALLET
without an audit row either way; the 15 Oct snapshot held 64,315 such lines, all created
that day, which the first load seeded at T0 (6 Oct). And a pull can leave a gap before
the next one (the 19 Oct pull starts at 18 Oct 00:03; the 17 Oct one ended at 20:27).

So a full snapshot, besides checking the replay (`reconcile`), corrects it. Per key,
against what the replica holds as of the snapshot's extract time `at`:

* seeded at T0 but created after T0 (a line's CREATE_DATE/TIME; a pallet's earliest
  line): retract the seed (a D at T0, AUDIT_ID 1, so after the seed and before every
  change) and insert it again at its creation;
* not in the replica at all: an insert at its creation, or at T0 when it is older
  (it never changed in the audit window, so it was there all along);
* alive in the replica, not in the snapshot: a delete when it left: the despatch time
  from SCWT_SHIPPED_PALLET when the pallet is there, else `at` (gone by then);
* in both, with a different UPDATE_SERIAL / MAINT_DATE / MAINT_TIME: an update with
  the snapshot row at its MAINT time (a change the audit pull did not carry);
* deleted in the replica, in the snapshot: an insert at its MAINT time.

A correction is never older than the key's latest version (at least a second after
it), so it always wins on <t>_current, and its version is in the same CSV band as the
replay's. Pure: the script (scripts/pallet_true_up.py) reads ClickHouse and publishes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterator
from zoneinfo import ZoneInfo

from audit import audit_commitseq

ONE_SECOND = timedelta(seconds=1)
# AUDIT_ID of a retraction at T0: above the seed's 0, below every real AUDIT_ID.
RETRACT_ID = 1


@dataclass
class KeyState:
    """What the replica holds for one key as of the extract time."""
    alive: bool
    last_ts: datetime                      # commit time of the latest version (UTC)
    serial: tuple                          # serial_of() of the latest image
    row: dict                              # the latest image, source column names
    seed_row: dict | None = None           # the T0 seed image, when the key has one
    first_change_ts: datetime | None = None  # the earliest version after the seed (and its retraction)
    retracted: bool = False                # an earlier true-up already retracted the seed


@dataclass(frozen=True)
class Correction:
    op: str              # I | U | D
    row: dict
    ts: datetime         # UTC
    commitseq: int
    reason: str


def local_ts(date, time, tz: ZoneInfo) -> datetime | None:
    """DATE + TIME columns (Johannesburg wall-clock) as UTC; None when either is blank."""
    d, t = str(date or "").strip(), str(time or "").strip()
    if not d or not t:
        return None
    try:
        local = datetime.strptime(f"{d[:10]} {t[:8].replace('.', ':')}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return local.replace(tzinfo=tz).astimezone(timezone.utc)


_INTEGRAL = re.compile(r"^-?\d+\.0*$")


def norm(v) -> str:
    """One spelling for a value read from a CSV and the same value read from ClickHouse."""
    if v is None:
        return ""
    s = str(v).strip()
    return s.split(".")[0] if _INTEGRAL.match(s) else s


def serial_of(row: dict) -> tuple:
    return tuple(norm(row.get(c)) for c in ("UPDATE_SERIAL", "MAINT_DATE", "MAINT_TIME"))


def plan(replica: dict[tuple, KeyState], snapshot: dict[tuple, dict], *, t0: datetime, at: datetime,
         created_at: Callable[[tuple, dict], datetime | None],
         gone_at: Callable[[tuple], datetime | None],
         maint_at: Callable[[dict], datetime | None]) -> Iterator[Correction]:
    """The corrections that make the replica equal the snapshot at `at` (rules above)."""

    def after(candidate: datetime | None, last: datetime) -> datetime:
        return max(min(candidate or at, at), last + ONE_SECOND)

    for k in replica.keys() | snapshot.keys():
        st, snap = replica.get(k), snapshot.get(k)

        if st is None:
            created = created_at(k, snap)
            ts = min(created, at) if created and created > t0 else t0
            yield Correction("I", snap, ts, audit_commitseq(ts, 0), "not in the audit")
            continue

        last = st.last_ts
        if st.seed_row is not None and not st.retracted:
            created = created_at(k, st.seed_row)
            if created and created > t0:
                yield Correction("D", st.seed_row, t0, audit_commitseq(t0, RETRACT_ID), "seeded before it was created")
                ts = min(created, at)
                if st.first_change_ts is not None:
                    ts = min(ts, st.first_change_ts - ONE_SECOND)
                if ts > t0:
                    yield Correction("I", st.seed_row, ts, audit_commitseq(ts, 0), "seeded before it was created")
                    if st.first_change_ts is None:
                        last = ts

        if st.alive and snap is None:
            ts = after(gone_at(k), last)
            yield Correction("D", st.row, ts, audit_commitseq(ts, 0), "gone without an audited delete")
        elif st.alive and serial_of(snap) != st.serial:
            ts = after(maint_at(snap), last)
            yield Correction("U", snap, ts, audit_commitseq(ts, 0), "changed outside the audit pull")
        elif not st.alive and snap is not None:
            ts = after(maint_at(snap), last)
            yield Correction("I", snap, ts, audit_commitseq(ts, 0), "deleted in the replica, in the snapshot")
