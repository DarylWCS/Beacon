"""The reserved-band commitseq. Gets a test because it is load-bearing for correctness
of <t>_current: it is the ReplacingMergeTree version, so an ordering mistake here is a
row that silently never updates."""

import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sequence import CSV_BAND, UINT128_MAX, is_csv_sequence, load_commitseq, to_hex  # noqa: E402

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
