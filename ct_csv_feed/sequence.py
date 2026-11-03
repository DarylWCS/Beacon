"""Synthetic commit sequence for CSV snapshot loads. Pure, no I/O.

`_commitseq` is the ReplacingMergeTree version on <t>_current and has to be comparable
against everything that ever writes the table -- seed rows (0) and, historically, DB2
rows carrying an IBMSNAP_COMMITSEQ log sequence number.

A CSV load takes one commitseq in a reserved high band, with the row's ordinal in
`intentseq`. One value per load, because a daily snapshot load *is* one logical
transaction: within a complete snapshot each primary key appears exactly once, so there
is never a version contest inside a load.

The band bit makes provenance a one-predicate test --

    SELECT count() FROM <t>_current WHERE _commitseq >= pow(2, 100)   -- from a CSV load
    SELECT count() FROM <t>_current WHERE _commitseq  > 0
                                     AND _commitseq  < pow(2, 100)    -- from DB2 CDC

-- independently of whatever magnitude DB2's LSNs reach, and it guarantees the ordering
the design calls for: on a key written by both sources the CSV always wins. That is only
correct while the table's DB2 feed is out of service; see decision 4 of
docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md.
"""

from datetime import datetime, timezone

# 2**100. Far above any DB2 log sequence number (10 bytes, so < 2**80 by construction)
# and far below the UInt128 ceiling (~3.4e38), leaving the whole low range to DB2 and
# ~2**100 of headroom above.
CSV_BAND = 1 << 100

# 2**101. A feed whose rows are the *final* state of a row another feed also writes
# (source_config.final_state -- the CSnx ship tables written over the plan tables, where
# a planned shipment moves to SCWT_SHIP_* once it ships) loads above every ordinary CSV
# load, so a plan file published after a ship file can never overwrite a shipped row.
# Final loads still order among themselves by load time. See
# docs/superpowers/plans/2026-11-03-ship-into-plan-tables.md.
FINAL_BAND = 1 << 101

# Widest value the ClickHouse column can hold. Asserted rather than assumed: a bad clock
# (or a caller passing milliseconds as microseconds) should fail here, not silently wrap
# inside the ReplacingMergeTree version.
UINT128_MAX = (1 << 128) - 1


def load_commitseq(load_time: datetime, final: bool = False) -> int:
    """The single commitseq every row of one load carries. `final` adds FINAL_BAND.

    Microsecond resolution: two loads of the same table in the same microsecond would
    tie, which in practice means the same file loaded twice in a tight loop. That case
    diffs to nothing anyway (identical files produce no delta), so it cannot corrupt
    state -- it can only fail to advance it.
    """
    if load_time.tzinfo is None:
        load_time = load_time.replace(tzinfo=timezone.utc)
    micros = int(load_time.astimezone(timezone.utc).timestamp() * 1_000_000)
    if micros <= 0:
        raise ValueError(f"load_time {load_time!r} is at or before the epoch")
    seq = CSV_BAND | (FINAL_BAND if final else 0) | micros
    if seq > UINT128_MAX:
        raise ValueError(f"commitseq {seq} does not fit UInt128")
    return seq


def to_hex(value: int) -> str:
    """The wire form. ct_replica_writer/message.py parses commitseq/intentseq with
    int(x, 16), so both travel as bare (unprefixed) hex."""
    if value < 0:
        raise ValueError(f"sequence value {value} is negative")
    return format(value, "032x")


def is_csv_sequence(commitseq: int) -> bool:
    """True for a commitseq minted by this module. The predicate the operator runbook
    and the rollback script use to tell the two sources apart."""
    return commitseq >= CSV_BAND


def is_final_sequence(commitseq: int) -> bool:
    """True for a commitseq from a final_state load (or the one-off ship backfill)."""
    return commitseq >= FINAL_BAND
