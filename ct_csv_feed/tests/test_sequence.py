"""The reserved-band commitseq. Gets a test because it is load-bearing for correctness
of <t>_current: it is the ReplacingMergeTree version, so an ordering mistake here is a
row that silently never updates."""

import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sequence import (  # noqa: E402
    CSV_BAND, FINAL_BAND, UINT128_MAX, is_csv_sequence, is_final_sequence, load_commitseq, to_hex,
)

# A realistic IBMSNAP_COMMITSEQ off CLICKS: 10 bytes, so < 2**80 by construction.
DB2_COMMITSEQ = int("0000000000d6e8a41f2c", 16)


def at(iso: str) -> datetime:
    return datetime.fromisoformat(iso).replace(tzinfo=timezone.utc)


def test_outranks_a_real_db2_commitseq():
    assert load_commitseq(at("2026-09-29T02:00:00")) > DB2_COMMITSEQ


def test_outranks_the_widest_possible_db2_commitseq():
    """IBMSNAP_COMMITSEQ is 10 bytes. The band must clear the whole range, not just the
    values CLICKS happens to have reached."""
    assert CSV_BAND > (1 << 80) - 1


def test_outranks_a_seed_row():
    assert load_commitseq(at("2026-09-29T02:00:00")) > 0


def test_monotonic_across_loads():
    a = load_commitseq(at("2026-09-29T02:00:00"))
    b = load_commitseq(at("2026-09-30T02:00:00"))
    assert b > a


def test_monotonic_at_one_second_apart():
    base = at("2026-09-29T02:00:00")
    assert load_commitseq(base + timedelta(seconds=1)) > load_commitseq(base)


def test_fits_uint128_far_into_the_future():
    assert load_commitseq(at("2200-01-01T00:00:00")) < UINT128_MAX


def test_naive_datetime_is_treated_as_utc():
    naive = datetime(2026, 9, 29, 2, 0, 0)
    assert load_commitseq(naive) == load_commitseq(naive.replace(tzinfo=timezone.utc))


def test_tz_aware_input_is_normalised():
    utc = at("2026-09-29T06:00:00")
    other = datetime(2026, 9, 29, 1, 0, 0, tzinfo=timezone(timedelta(hours=-5)))
    assert load_commitseq(other) == load_commitseq(utc)


def test_pre_epoch_is_rejected():
    with pytest.raises(ValueError):
        load_commitseq(datetime(1969, 1, 1, tzinfo=timezone.utc))


def test_is_csv_sequence_separates_the_two_sources():
    assert is_csv_sequence(load_commitseq(at("2026-09-29T02:00:00")))
    assert not is_csv_sequence(DB2_COMMITSEQ)
    assert not is_csv_sequence(0)


def test_hex_round_trips_as_the_writer_parses_it():
    """ct_replica_writer/message.py does int(m["commitseq"], 16) -- bare hex, no 0x."""
    seq = load_commitseq(at("2026-09-29T02:00:00"))
    text = to_hex(seq)
    assert not text.startswith("0x")
    assert int(text, 16) == seq


def test_hex_is_fixed_width_so_it_sorts_as_text_too():
    assert len(to_hex(0)) == len(to_hex(load_commitseq(at("2026-09-29T02:00:00")))) == 32


def test_negative_is_rejected():
    with pytest.raises(ValueError):
        to_hex(-1)


# --- final_state loads (ship rows over plan rows) ---------------------------------------


def test_final_load_beats_a_later_ordinary_load():
    """The point of the band: a plan file published after a ship file must not win."""
    ship = load_commitseq(at("2026-11-03T01:00:00"), final=True)
    later_plan = load_commitseq(at("2036-11-03T01:00:00"))
    assert ship > later_plan


def test_final_loads_still_order_by_time():
    a = load_commitseq(at("2026-11-03T01:00:00"), final=True)
    b = load_commitseq(at("2026-11-04T01:00:00"), final=True)
    assert b > a


def test_final_load_is_still_a_csv_sequence_and_fits_uint128():
    seq = load_commitseq(at("2026-11-03T01:00:00"), final=True)
    assert is_csv_sequence(seq) and is_final_sequence(seq)
    assert seq <= UINT128_MAX
    assert len(to_hex(seq)) == 32


def test_ordinary_load_is_not_final():
    seq = load_commitseq(at("2026-11-03T01:00:00"))
    assert is_csv_sequence(seq) and not is_final_sequence(seq)
    assert seq < FINAL_BAND


def test_final_band_matches_the_backfill_sql():
    """scripts/clickhouse/oneoff/20261103_ship_into_plan.sql bands the copied rows with
    bitShiftLeft(toUInt128(1), 101); the two must be the same bit."""
    assert FINAL_BAND == 1 << 101 and FINAL_BAND > CSV_BAND
