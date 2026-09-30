"""Reading, validating and sorting snapshots."""

import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reader import (  # noqa: E402
    CSVReadError,
    coerce_row,
    promote_baseline,
    read_baseline,
    read_rows,
    resolve_path,
    sorted_rows,
    stage_snapshot,
    validate_header,
)

COLS = ["K", "NAME", "QTY"]


def write(tmp_path, name, text, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


# -- header validation ---


def test_missing_mapped_column_is_rejected_and_named():
    with pytest.raises(CSVReadError) as e:
        validate_header(["K", "NAME"], COLS, "f.csv")
    assert "QTY" in str(e.value)


def test_header_check_is_case_sensitive():
    """The feed's column names come from the DB2 catalog, so they are upper case. A
    lower-case header is a mismatch, not a near-miss to be forgiven."""
    with pytest.raises(CSVReadError):
        validate_header(["k", "name", "qty"], COLS, "f.csv")


def test_extra_columns_are_returned_not_rejected():
    assert validate_header(["K", "NAME", "QTY", "SPARE"], COLS, "f.csv") == ["SPARE"]


def test_empty_file_is_rejected():
    with pytest.raises(CSVReadError):
        validate_header(None, COLS, "f.csv")


# -- value conventions ---


def test_empty_cell_becomes_none_not_empty_string():
    """"" into a Nullable(Int32) fails the insert, which is why this coercion exists."""
    assert coerce_row({"a": "", "b": "x"}, "") == {"a": None, "b": "x"}


def test_custom_null_token():
    assert coerce_row({"a": "\\N", "b": ""}, "\\N") == {"a": None, "b": ""}


# -- reading ---


def test_reads_and_projects_to_the_feeds_columns(tmp_path):
    path = write(tmp_path, "t.csv", "K,NAME,QTY,SPARE\n1,a,5,zzz\n2,b,,yyy\n")
    assert list(read_rows(path, COLS)) == [
        {"K": "1", "NAME": "a", "QTY": "5"},
        {"K": "2", "NAME": "b", "QTY": None},
    ]


def test_projection_means_an_added_unmapped_column_is_not_a_change(tmp_path):
    """The extract gaining a column nobody mapped must not make every row look updated."""
    before = list(read_rows(write(tmp_path, "a.csv", "K,NAME,QTY\n1,a,5\n"), COLS))
    after = list(read_rows(write(tmp_path, "b.csv", "K,NAME,QTY,NEW\n1,a,5,x\n"), COLS))
    assert before == after


def test_bom_is_absorbed(tmp_path):
    path = write(tmp_path, "bom.csv", "﻿K,NAME,QTY\n1,a,5\n")
    assert list(read_rows(path, COLS))[0]["K"] == "1"


def test_quoted_field_containing_the_delimiter(tmp_path):
    path = write(tmp_path, "q.csv", 'K,NAME,QTY\n1,"Smith, J",5\n')
    assert list(read_rows(path, COLS))[0]["NAME"] == "Smith, J"


def test_quoted_field_containing_a_newline(tmp_path):
    path = write(tmp_path, "nl.csv", 'K,NAME,QTY\n1,"two\nlines",5\n')
    assert list(read_rows(path, COLS))[0]["NAME"] == "two\nlines"


def test_alternative_delimiter(tmp_path):
    path = write(tmp_path, "p.csv", "K|NAME|QTY\n1|a|5\n")
    assert list(read_rows(path, COLS, delimiter="|"))[0]["NAME"] == "a"


def test_gzip_is_transparent(tmp_path):
    p = tmp_path / "t.csv.gz"
    p.write_bytes(gzip.compress(b"K,NAME,QTY\n1,a,5\n"))
    assert list(read_rows(str(p), COLS))[0]["K"] == "1"


def test_short_row_is_rejected_with_its_line_number(tmp_path):
    """A row that disagrees with its own header means a truncated or corrupt extract.
    Loading it partially would look like a pile of deletes on the next diff."""
    path = write(tmp_path, "short.csv", "K,NAME,QTY\n1,a,5\n2,b\n")
    with pytest.raises(CSVReadError) as e:
        list(read_rows(path, COLS))
    assert "line 3" in str(e.value)


def test_long_row_is_rejected(tmp_path):
    path = write(tmp_path, "long.csv", "K,NAME,QTY\n1,a,5,extra\n")
    with pytest.raises(CSVReadError):
        list(read_rows(path, COLS))


# -- sorting ---


def test_sorts_in_memory_when_it_fits(tmp_path):
    rows = [{"K": k} for k in ["3", "1", "2"]]
    assert [r["K"] for r in sorted_rows(rows, ["K"], str(tmp_path))] == ["1", "2", "3"]


def test_external_sort_merges_runs(tmp_path):
    """Chunk size of 2 over 7 rows forces four spilled runs and a heap merge."""
    rows = [{"K": f"{k:02d}"} for k in [7, 3, 9, 1, 5, 2, 8]]
    out = [r["K"] for r in sorted_rows(rows, ["K"], str(tmp_path), chunk_rows=2)]
    assert out == ["01", "02", "03", "05", "07", "08", "09"]


def test_external_sort_preserves_nulls_through_the_spill(tmp_path):
    """Runs spill as JSON, not CSV, precisely so None survives the round trip -- CSV
    would bring it back as "" and undo the null coercion before the diff sees it."""
    rows = [{"K": "2", "NAME": None}, {"K": "1", "NAME": "a"}]
    out = list(sorted_rows(rows, ["K"], str(tmp_path), chunk_rows=1))
    assert out == [{"K": "1", "NAME": "a"}, {"K": "2", "NAME": None}]


def test_sort_is_stable_against_the_diffs_key_function(tmp_path):
    rows = [{"A": "1", "B": "9"}, {"A": "1", "B": "2"}]
    out = list(sorted_rows(rows, ["A", "B"], str(tmp_path)))
    assert [r["B"] for r in out] == ["2", "9"]


# -- baselines ---


def test_stage_then_promote_round_trips(tmp_path):
    staging = str(tmp_path / "f.staging.jsonl")
    baseline = str(tmp_path / "f.baseline.jsonl")
    rows = [{"K": "1", "NAME": None}, {"K": "2", "NAME": "b"}]

    assert stage_snapshot(rows, staging) == 2
    assert not os.path.exists(baseline)      # staging does not advance the baseline

    promote_baseline(staging, baseline)
    assert list(read_baseline(baseline)) == rows
    assert not os.path.exists(staging)


def test_promote_replaces_an_existing_baseline(tmp_path):
    baseline = str(tmp_path / "f.baseline.jsonl")
    stage_snapshot([{"K": "old"}], baseline)
    staging = str(tmp_path / "f.staging.jsonl")
    stage_snapshot([{"K": "new"}], staging)
    promote_baseline(staging, baseline)
    assert list(read_baseline(baseline)) == [{"K": "new"}]


def test_missing_baseline_says_to_seed(tmp_path):
    with pytest.raises(CSVReadError) as e:
        read_baseline(str(tmp_path / "nope.jsonl"))
    assert "seed" in str(e.value).lower()


# -- path safety ---


def test_path_escaping_the_root_is_refused(tmp_path):
    with pytest.raises(CSVReadError):
        resolve_path(str(tmp_path), "../../etc/passwd")


def test_path_inside_the_root_resolves(tmp_path):
    (tmp_path / "sub").mkdir()
    assert resolve_path(str(tmp_path), "sub/t.csv") == os.path.realpath(str(tmp_path / "sub" / "t.csv"))


def test_empty_file_name_is_refused(tmp_path):
    with pytest.raises(CSVReadError):
        resolve_path(str(tmp_path), "")


# -- snapshot resolution (literal names and globs) ---


def test_literal_name_resolves_to_that_file(tmp_path):
    from reader import resolve_snapshot
    write(tmp_path, "T.csv", "K\n1\n")
    assert resolve_snapshot(str(tmp_path), "T.csv").endswith("T.csv")


def test_literal_name_that_is_missing_is_an_error(tmp_path):
    from reader import resolve_snapshot
    with pytest.raises(CSVReadError):
        resolve_snapshot(str(tmp_path), "nope.csv")


def test_glob_picks_the_newest_drop_by_name(tmp_path):
    """Dated drops accumulate; the latest date wins. Chosen by name, not mtime, so
    re-copying an older file cannot make it look like today's."""
    from reader import resolve_snapshot
    for name in ("T_2026-09-27.csv", "T_2026-09-29.csv", "T_2026-09-28.csv"):
        write(tmp_path, name, "K\n1\n")
    assert os.path.basename(resolve_snapshot(str(tmp_path), "T_*.csv")) == "T_2026-09-29.csv"


def test_compact_dates_sort_correctly_too(tmp_path):
    from reader import resolve_snapshot
    for name in ("T_20260929.csv", "T_20261001.csv", "T_20260930.csv"):
        write(tmp_path, name, "K\n1\n")
    assert os.path.basename(resolve_snapshot(str(tmp_path), "T_*.csv")) == "T_20261001.csv"


def test_glob_with_no_match_is_an_error(tmp_path):
    from reader import resolve_snapshot
    with pytest.raises(CSVReadError):
        resolve_snapshot(str(tmp_path), "T_*.csv")


def test_glob_with_no_match_can_be_tolerated(tmp_path):
    """The watch loop asks with must_exist=False: nothing dropped yet is not an error."""
    from reader import resolve_snapshot
    assert resolve_snapshot(str(tmp_path), "T_*.csv", must_exist=False)


def test_glob_ignores_directories(tmp_path):
    from reader import resolve_snapshot
    write(tmp_path, "T_2026-09-28.csv", "K\n1\n")
    (tmp_path / "T_2026-09-30.csv").mkdir()
    assert os.path.basename(resolve_snapshot(str(tmp_path), "T_*.csv")) == "T_2026-09-28.csv"


def test_glob_cannot_escape_the_root(tmp_path):
    from reader import resolve_snapshot
    with pytest.raises(CSVReadError):
        resolve_snapshot(str(tmp_path), "../*.csv")
