"""Snapshot diff: yesterday's file against today's, as a merge-join. Pure, no I/O.

Both sides arrive sorted by primary key and are walked in lockstep, so memory is
constant regardless of table size -- a 10-million-row snapshot diffs in the same space
as a 10-row one.

    key in today only        -> I
    key in both, row differs -> U
    key in both, row same    -> nothing
    key in baseline only     -> D, carrying the baseline's row image

Diffing file against file rather than file against <t>_current is what makes the deletes
safe. The baseline contains only rows this feed previously supplied, so a D can only
ever retract something the CSV itself wrote. Reading the baseline back from ClickHouse
would see every other row in the table as "missing from today's file" and delete it.

See docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md, decision 5.
"""

import logging
from dataclasses import dataclass
from typing import Iterable, Iterator

logger = logging.getLogger(__name__)

Key = tuple

# `diff` emits unchanged rows under this op so a caller that wants the full picture
# can see them; `diff_changes` counts and drops them.
OP_UNCHANGED = ""


@dataclass(frozen=True)
class Change:
    op: str          # I | U | D
    key: Key
    row: dict        # today's image for I/U, the baseline's for D


@dataclass
class DiffStats:
    inserts: int = 0
    updates: int = 0
    deletes: int = 0
    unchanged: int = 0

    @property
    def changed(self) -> int:
        return self.inserts + self.updates + self.deletes

    @property
    def total(self) -> int:
        return self.changed + self.unchanged

    def __str__(self) -> str:
        return (
            f"I={self.inserts} U={self.updates} D={self.deletes} "
            f"unchanged={self.unchanged} ({self.changed}/{self.total} rows changed)"
        )


class OutOfOrderError(ValueError):
    """A side was not sorted by key. The merge-join would silently produce nonsense
    deletes, so it stops instead."""


class NullKeyError(ValueError):
    """A primary key column is empty.

    Primary key columns are the sorting key of <t>_current and are forced non-Nullable
    whatever the feed says (ct_replica_writer/schema.py:column_type), so a null here
    cannot be stored. Catching it by name beats the TypeError that comparing None
    against a string would otherwise raise somewhere inside the merge.
    """


class DuplicateKeyError(ValueError):
    """One snapshot carries a key twice.

    A complete snapshot of a table with this primary key cannot do that, so it means the
    feed's primary_key_columns do not actually identify a row in the extract. Landing it
    anyway would write one arbitrary row per key into <t>_current and look correct.
    """


def key_of(row: dict, pk_columns: Iterable[str]) -> Key:
    """The sort/join key. Values are compared as they come off the CSV -- strings -- so
    the ordering only has to be *consistent* between the two sides, not numeric. The
    reader sorts with this same function, which is what makes that true."""
    key = tuple(row.get(c) for c in pk_columns)
    if any(v is None for v in key):
        null_cols = [c for c, v in zip(pk_columns, key) if v is None]
        raise NullKeyError(f"row has no value for primary key column(s) {null_cols}: {row!r}")
    return key


def _advance(it: Iterator[dict], pk_columns, side: str, prev_key: Key | None) -> tuple[dict | None, Key | None]:
    row = next(it, None)
    if row is None:
        return None, None
    key = key_of(row, pk_columns)
    if prev_key is not None:
        if key == prev_key:
            raise DuplicateKeyError(
                f"{side} snapshot has key {key!r} more than once -- the feed's "
                f"primary_key_columns {list(pk_columns)} do not identify a row in this extract"
            )
        if key < prev_key:
            raise OutOfOrderError(f"{side} snapshot is not sorted by key: {key!r} follows {prev_key!r}")
    return row, key


def diff(
    baseline: Iterable[dict],
    today: Iterable[dict],
    pk_columns: Iterable[str],
) -> Iterator[Change]:
    """Yield one Change per differing key, in key order.

    Both iterables must be sorted by `pk_columns` and free of duplicate keys; both
    conditions are checked as the walk proceeds rather than assumed.

    Comparison is on the whole row dict. Both sides come from the same reader with the
    same column set, so a column added to the extract between two days shows up as every
    row differing -- which is the truthful answer: the new column's values are genuinely
    not in <t>_current yet.
    """
    pk_columns = list(pk_columns)
    if not pk_columns:
        raise ValueError("diff requires at least one primary key column")

    b_it, t_it = iter(baseline), iter(today)
    b_row, b_key = _advance(b_it, pk_columns, "baseline", None)
    t_row, t_key = _advance(t_it, pk_columns, "today", None)

    while b_row is not None or t_row is not None:
        if t_row is None or (b_row is not None and b_key < t_key):
            yield Change("D", b_key, b_row)
            b_row, b_key = _advance(b_it, pk_columns, "baseline", b_key)
        elif b_row is None or t_key < b_key:
            yield Change("I", t_key, t_row)
            t_row, t_key = _advance(t_it, pk_columns, "today", t_key)
        else:
            if b_row != t_row:
                yield Change("U", t_key, t_row)
            else:
                yield Change(OP_UNCHANGED, t_key, t_row)
            b_row, b_key = _advance(b_it, pk_columns, "baseline", b_key)
            t_row, t_key = _advance(t_it, pk_columns, "today", t_key)


def merge_baseline(
    baseline: Iterable[dict],
    today: Iterable[dict],
    pk_columns: Iterable[str],
) -> Iterator[dict]:
    """The baseline to keep when rows missing from a drop are kept: every key seen so
    far, with today's row winning where both sides have it. Key order, so it can be
    the "baseline" side of tomorrow's diff.

    Without this, a drop that leaves a row out would make tomorrow's diff see that row
    as new again if it reappeared -- and a file of only new and changed rows would
    shrink the baseline to itself.
    """
    pk_columns = list(pk_columns)
    b_it, t_it = iter(baseline), iter(today)
    b_row, b_key = _advance(b_it, pk_columns, "baseline", None)
    t_row, t_key = _advance(t_it, pk_columns, "today", None)
    while b_row is not None or t_row is not None:
        if t_row is None or (b_row is not None and b_key < t_key):
            yield b_row
            b_row, b_key = _advance(b_it, pk_columns, "baseline", b_key)
        elif b_row is None or t_key < b_key:
            yield t_row
            t_row, t_key = _advance(t_it, pk_columns, "today", t_key)
        else:
            yield t_row
            b_row, b_key = _advance(b_it, pk_columns, "baseline", b_key)
            t_row, t_key = _advance(t_it, pk_columns, "today", t_key)


def diff_changes(
    baseline: Iterable[dict],
    today: Iterable[dict],
    pk_columns: Iterable[str],
    stats: DiffStats | None = None,
) -> Iterator[Change]:
    """`diff` with unchanged rows dropped and counted.

    The unchanged rows are the whole point of diffing -- on a typical day they are most
    of the file -- so they are counted here and never leave the generator.
    """
    stats = stats if stats is not None else DiffStats()
    for change in diff(baseline, today, pk_columns):
        if change.op == "I":
            stats.inserts += 1
        elif change.op == "U":
            stats.updates += 1
        elif change.op == "D":
            stats.deletes += 1
        else:
            stats.unchanged += 1
            continue
        yield change
