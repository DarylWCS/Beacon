"""Parsing csv feeds out of the Config API's batch-feed list."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from feeds import parse_feeds  # noqa: E402


def feed(**over):
    item = {
        "id": "f1",
        "name": "SCWT_TASK",
        "source_type": "csv",
        "source_config": {"file": "SCWT_TASK.csv"},
        "target_schema": "ct_master",
        "target_table": "scwt_task",
        "primary_key_columns": ["cpy_cd", "task_id"],
        "columns": [
            {"source_column": "CPY_CD", "target_column": "cpy_cd", "ordinal": 0},
            {"source_column": "TASK_ID", "target_column": "task_id", "ordinal": 1},
            {"source_column": "STATUS", "target_column": "task_status", "ordinal": 2},
        ],
    }
    item.update(over)
    return item


def test_parses_a_csv_feed():
    f = parse_feeds([feed()])["f1"]
    assert f.file == "SCWT_TASK.csv"
    assert f.source_columns == ("CPY_CD", "TASK_ID", "STATUS")


def test_db2_feeds_are_ignored():
    """The same endpoint serves both kinds of cdc feed; this service wants only its own."""
    assert parse_feeds([feed(source_type="db2")]) == {}


def test_primary_key_is_translated_from_target_to_source_names():
    """primary_key_columns are the ClickHouse sorting key, so they are *target* names.
    The diff runs on source-named rows, so they have to be translated or every key
    lookup silently returns None."""
    assert parse_feeds([feed()])["f1"].primary_key_columns == ("CPY_CD", "TASK_ID")


def test_primary_key_order_follows_the_sorting_key_not_the_column_list():
    f = parse_feeds([feed(primary_key_columns=["task_id", "cpy_cd"])])["f1"]
    assert f.primary_key_columns == ("TASK_ID", "CPY_CD")


def test_columns_are_ordered_by_ordinal_not_by_api_order():
    shuffled = feed()
    shuffled["columns"] = list(reversed(shuffled["columns"]))
    assert parse_feeds([shuffled])["f1"].source_columns == ("CPY_CD", "TASK_ID", "STATUS")


def test_feed_without_a_file_is_skipped():
    assert parse_feeds([feed(source_config={})]) == {}


def test_feed_without_a_primary_key_is_skipped():
    assert parse_feeds([feed(primary_key_columns=[])]) == {}


def test_feed_without_columns_is_skipped():
    assert parse_feeds([feed(columns=[])]) == {}


def test_unmapped_primary_key_column_is_skipped():
    """A key column with no source mapping would surface as a null-key error on the
    first row; catching it at load time names the feed instead."""
    assert parse_feeds([feed(primary_key_columns=["cpy_cd", "not_mapped"])]) == {}


def test_dialect_defaults():
    f = parse_feeds([feed()])["f1"]
    assert (f.delimiter, f.encoding, f.null_token) == (",", "utf-8-sig", "")


def test_dialect_overrides_are_honoured():
    f = parse_feeds([feed(source_config={
        "file": "t.csv", "delimiter": "|", "encoding": "latin-1", "null_token": "\\N",
    })])["f1"]
    assert (f.delimiter, f.encoding, f.null_token) == ("|", "latin-1", "\\N")


def test_business_date_defaults_to_filename():
    assert parse_feeds([feed()])["f1"].business_date_from == "filename"


def test_source_table_falls_back_to_the_target_table():
    """The envelope's schema/table are cosmetic downstream -- the writers key on feed_id
    -- but they should still say something recognisable in the stream."""
    assert parse_feeds([feed()])["f1"].source_table == "scwt_task"


def test_baseline_slug_is_the_feed_id_not_the_name():
    """Renaming a feed must not orphan its baseline; an orphaned baseline would make
    the next run fail as un-seeded, and re-adopting it would skip a day of changes."""
    assert parse_feeds([feed(name="renamed")])["f1"].slug == "f1"


def test_missing_rows_defaults_to_keep():
    assert parse_feeds([feed()])["f1"].keep_missing is True


def test_missing_rows_delete_is_honoured():
    f = feed(source_config={"file": "SCWT_TASK.csv", "missing_rows": "delete"})
    assert parse_feeds([f])["f1"].keep_missing is False


def test_final_state_defaults_to_false():
    assert parse_feeds([feed()])["f1"].final_state is False


def test_final_state_is_honoured():
    f = feed(source_config={"file": "SCWT_SHIP_HDR.csv", "final_state": True})
    assert parse_feeds([f])["f1"].final_state is True


def test_final_state_must_be_a_real_boolean():
    """A string "false" must not switch the band on."""
    f = feed(source_config={"file": "SCWT_SHIP_HDR.csv", "final_state": "false"})
    assert parse_feeds([f])["f1"].final_state is False


def test_final_state_with_audit_is_skipped():
    f = feed(source_config={"file": "SCWT_PALLET.csv", "final_state": True,
                            "audit": {"file": "SCWA_PALLET.csv"}})
    assert parse_feeds([f]) == {}
