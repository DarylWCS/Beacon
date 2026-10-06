"""The merge-join. This is the module that decides what gets deleted, so it gets the
most attention: a wrong D retracts a row from <t>_current that nothing will put back."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from diff import (  # noqa: E402
    DiffStats,
    DuplicateKeyError,
    NullKeyError,
    OutOfOrderError,
    diff_changes,
    key_of,
)


def rows(*pairs):
    return [{"k": k, "v": v} for k, v in pairs]


def run(baseline, today, pk=("k",)):
    stats = DiffStats()
    out = [(c.op, c.key[0], c.row["v"]) for c in diff_changes(baseline, today, pk, stats)]
    return out, stats


def test_insert_update_delete_and_unchanged():
    out, stats = run(
        rows(("1", "a"), ("2", "b"), ("4", "d")),
        rows(("1", "a"), ("2", "B"), ("3", "c")),
    )
    assert out == [("U", "2", "B"), ("I", "3", "c"), ("D", "4", "d")]
    assert (stats.inserts, stats.updates, stats.deletes, stats.unchanged) == (1, 1, 1, 1)


def test_identical_snapshots_produce_nothing():
    out, stats = run(rows(("1", "a"), ("2", "b")), rows(("1", "a"), ("2", "b")))
    assert out == []
    assert stats.changed == 0
    assert stats.unchanged == 2


def test_empty_today_deletes_everything():
    """A truncated or empty extract wipes the table. The diff reports it faithfully --
    guarding against it is the reader's job (it rejects a malformed file), not this
    module's, which must stay a pure statement of what the two files say."""
    out, _ = run(rows(("1", "a"), ("2", "b")), [])
    assert out == [("D", "1", "a"), ("D", "2", "b")]


def test_empty_baseline_inserts_everything():
    out, _ = run([], rows(("1", "a"), ("2", "b")))
    assert out == [("I", "1", "a"), ("I", "2", "b")]


def test_both_empty():
    out, stats = run([], [])
    assert out == []
    assert stats.total == 0


def test_delete_carries_the_baseline_image_not_todays():
    """A D must publish the row as it last was: ct-replica-current writes it with
    is_deleted=1, and ct-replica-raw keeps it as history. There is no 'today' image for
    a deleted key, so taking one would mean inventing it."""
    (op, key, value), = [(c.op, c.key[0], c.row["v"]) for c in diff_changes(
        rows(("9", "gone")), [], ("k",), DiffStats())]
    assert (op, key, value) == ("D", "9", "gone")


def test_leading_and_trailing_runs_on_both_sides():
    out, _ = run(
        rows(("1", "x"), ("5", "x"), ("9", "x")),
        rows(("0", "n"), ("5", "x"), ("7", "n")),
    )
    assert out == [("I", "0", "n"), ("D", "1", "x"), ("I", "7", "n"), ("D", "9", "x")]


def test_composite_key_in_feed_order_not_column_order():
    """primary_key_columns need not be the leading columns of the row, and their order
    is the sorting key's, not the file's."""
    baseline = [{"whse": "01", "cpy": "A", "v": "1"}]
    today = [{"whse": "01", "cpy": "A", "v": "2"}]
    changes = list(diff_changes(baseline, today, ("cpy", "whse"), DiffStats()))
    assert [(c.op, c.key) for c in changes] == [("U", ("A", "01"))]


def test_unsorted_input_is_rejected():
    with pytest.raises(OutOfOrderError):
        list(diff_changes(rows(("2", "b"), ("1", "a")), [], ("k",), DiffStats()))


def test_duplicate_key_is_rejected():
    """Two rows with one key means primary_key_columns does not identify a row. Landing
    it would write one arbitrary row per key and look entirely correct."""
    with pytest.raises(DuplicateKeyError):
        list(diff_changes([], rows(("1", "a"), ("1", "b")), ("k",), DiffStats()))


def test_null_key_is_rejected():
    with pytest.raises(NullKeyError):
        list(diff_changes([], [{"k": None, "v": "a"}], ("k",), DiffStats()))


def test_key_of_reports_which_column_was_null():
    with pytest.raises(NullKeyError) as e:
        key_of({"cpy": "A", "whse": None}, ("cpy", "whse"))
    assert "whse" in str(e.value)


def test_no_pk_columns_is_rejected():
    with pytest.raises(ValueError):
        list(diff_changes([], [], ()))


def test_null_value_change_is_detected():
    """"" -> NULL is a real change and must not be mistaken for equality; the reader
    coerces both sides with the same null token, so only a genuine difference reaches here."""
    out, _ = run([{"k": "1", "v": ""}], [{"k": "1", "v": None}])
    assert [o[0] for o in out] == ["U"]


def test_merge_baseline_keeps_every_key_and_prefers_today():
    from diff import merge_baseline
    base = [{"K": "1", "V": "a"}, {"K": "2", "V": "b"}, {"K": "4", "V": "d"}]
    today = [{"K": "2", "V": "B"}, {"K": "3", "V": "c"}]
    assert list(merge_baseline(base, today, ["K"])) == [
        {"K": "1", "V": "a"}, {"K": "2", "V": "B"}, {"K": "3", "V": "c"}, {"K": "4", "V": "d"},
    ]
