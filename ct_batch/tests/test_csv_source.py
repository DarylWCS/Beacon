"""CSVSource -- the read side of a csv feed's initial seed.

The seed path is the only way a full snapshot reaches ClickHouse: routing it through
ct.replica instead would overrun the stream's MAXLEN. So this source feeds the ordinary
runner -> ClickHouseSink cdc seed body, and its job is just to hand over clean rows.
"""

import gzip
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

for _mod in ("ibm_db", "ibm_db_dbi"):
    sys.modules.setdefault(_mod, types.ModuleType(_mod))

from sources.csv_source import CSVConfigError, CSVSource, coerce_row, resolve_path  # noqa: E402


class Cfg:
    def __init__(self, root):
        self.csv_root = str(root)


def src(tmp_path):
    return CSVSource(Cfg(tmp_path))


def write(tmp_path, name, text):
    (tmp_path / name).write_text(text, encoding="utf-8")
    return {"file": name}


# -- discovery ---


def test_discover_returns_the_header_as_varchar_columns(tmp_path):
    """Every column is VARCHAR on purpose. A CSV carries no types, and a guess would
    look authoritative while being wrong about DECIMAL(p,s) -- which the replica tables
    depend on. A converted feed keeps the types it already has from the DB2 catalog."""
    cfg = write(tmp_path, "t.csv", "CPY_CD,TASK_ID\nCLICK,1\n")
    assert src(tmp_path).discover_columns(cfg) == [
        {"name": "CPY_CD", "type": "VARCHAR", "nullable": True},
        {"name": "TASK_ID", "type": "VARCHAR", "nullable": True},
    ]


def test_discover_on_an_empty_file_is_an_error(tmp_path):
    cfg = write(tmp_path, "empty.csv", "")
    with pytest.raises(CSVConfigError):
        src(tmp_path).discover_columns(cfg)


# -- fetch ---


def test_fetch_yields_batches_of_the_requested_size(tmp_path):
    cfg = write(tmp_path, "t.csv", "K\n" + "".join(f"{i}\n" for i in range(5)))
    batches = list(src(tmp_path).fetch(cfg, None, None, 2))
    assert [len(b) for b in batches] == [2, 2, 1]


def test_fetch_keys_rows_by_source_column_name(tmp_path):
    cfg = write(tmp_path, "t.csv", "CPY_CD,TASK_ID\nCLICK,1\n")
    assert list(src(tmp_path).fetch(cfg, None, None, 10))[0] == [{"CPY_CD": "CLICK", "TASK_ID": "1"}]


def test_empty_cell_becomes_none(tmp_path):
    """runner._map_row hands these straight to the sink; "" into a Nullable(Int32)
    fails to encode, None does not."""
    cfg = write(tmp_path, "t.csv", "A,B\nx,\n")
    assert list(src(tmp_path).fetch(cfg, None, None, 10))[0][0]["B"] is None


def test_custom_null_token(tmp_path):
    cfg = write(tmp_path, "t.csv", "A,B\nx,\\N\n")
    cfg["null_token"] = "\\N"
    assert list(src(tmp_path).fetch(cfg, None, None, 10))[0][0]["B"] is None


def test_alternative_delimiter(tmp_path):
    cfg = write(tmp_path, "t.csv", "A|B\n1|2\n")
    cfg["delimiter"] = "|"
    assert list(src(tmp_path).fetch(cfg, None, None, 10))[0][0] == {"A": "1", "B": "2"}


def test_bom_is_absorbed(tmp_path):
    (tmp_path / "b.csv").write_text("﻿A,B\n1,2\n", encoding="utf-8")
    assert list(src(tmp_path).fetch({"file": "b.csv"}, None, None, 10))[0][0]["A"] == "1"


def test_gzip_is_transparent(tmp_path):
    (tmp_path / "t.csv.gz").write_bytes(gzip.compress(b"A,B\n1,2\n"))
    assert list(src(tmp_path).fetch({"file": "t.csv.gz"}, None, None, 10))[0][0]["A"] == "1"


def test_short_row_is_rejected_with_its_line_number(tmp_path):
    cfg = write(tmp_path, "t.csv", "A,B\n1,2\n3\n")
    with pytest.raises(CSVConfigError) as e:
        list(src(tmp_path).fetch(cfg, None, None, 10))
    assert "line 3" in str(e.value)


def test_long_row_is_rejected(tmp_path):
    cfg = write(tmp_path, "t.csv", "A,B\n1,2,3\n")
    with pytest.raises(CSVConfigError):
        list(src(tmp_path).fetch(cfg, None, None, 10))


def test_header_only_file_yields_nothing(tmp_path):
    cfg = write(tmp_path, "t.csv", "A,B\n")
    assert list(src(tmp_path).fetch(cfg, None, None, 10)) == []


def test_watermark_arguments_are_ignored(tmp_path):
    """A snapshot is read whole; the runner only passes a watermark for
    load_mode=incremental, which a csv cdc feed never is."""
    cfg = write(tmp_path, "t.csv", "A\n1\n2\n")
    assert len(list(src(tmp_path).fetch(cfg, "A", "1", 10))[0]) == 2


# -- configuration errors ---


def test_missing_root_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("CSV_ROOT", raising=False)
    with pytest.raises(CSVConfigError):
        CSVSource(types.SimpleNamespace(csv_root="")).open()


def test_root_that_is_not_a_directory_is_refused(tmp_path):
    p = tmp_path / "file.txt"
    p.write_text("x")
    with pytest.raises(CSVConfigError):
        CSVSource(Cfg(p)).open()


def test_path_escaping_the_root_is_refused(tmp_path):
    with pytest.raises(CSVConfigError):
        resolve_path(str(tmp_path), "../../etc/passwd")


def test_missing_file_name_is_refused(tmp_path):
    with pytest.raises(CSVConfigError):
        src(tmp_path).fetch({}, None, None, 10).__next__()


def test_coerce_row_leaves_other_values_as_strings(tmp_path):
    """Decimals, dates and times stay text: the sink's coercers and ClickHouse parse
    them from the target column's type, exactly as they do for DB2."""
    assert coerce_row({"D": "12.3400", "T": "2026-09-29"}, "") == {"D": "12.3400", "T": "2026-09-29"}


# -- trim_char (CSNX-15279: location codes padded to 14 characters) ---


def test_trim_char_right_trims_text_values(tmp_path):
    cfg = write(tmp_path, "t.csv", "LOCATION,AISLE\nAE26A         ,AE  \n")
    cfg["trim_char"] = True
    assert list(src(tmp_path).fetch(cfg, None, None, 10))[0][0] == {"LOCATION": "AE26A", "AISLE": "AE"}


def test_without_trim_char_padding_is_kept(tmp_path):
    cfg = write(tmp_path, "t.csv", "LOCATION\nAE26A   \n")
    assert list(src(tmp_path).fetch(cfg, None, None, 10))[0][0] == {"LOCATION": "AE26A   "}


def test_trim_char_keeps_leading_spaces_and_nulls(tmp_path):
    cfg = write(tmp_path, "t.csv", "A,B\n  x  ,(null)\n")
    cfg["trim_char"] = True
    cfg["null_token"] = "(null)"
    assert list(src(tmp_path).fetch(cfg, None, None, 10))[0][0] == {"A": "  x", "B": None}
