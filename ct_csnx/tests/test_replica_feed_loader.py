"""Which cdc feeds the DB2 poller takes responsibility for.

`load_mode=cdc` no longer implies "polled from a DB2 CD table": a csv feed replicates
the same <t>_raw / <t>_current tables from daily snapshot files. Both kinds come back
from the same endpoint, so the poller has to tell them apart.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from replica_feed_loader import _parse  # noqa: E402


def db2_feed(**over):
    item = {
        "id": "f1",
        "source_type": "db2",
        "source_config": {"schema": "CSNX", "table": "SCWT_TASK"},
    }
    item.update(over)
    return item


def test_db2_feed_is_polled():
    feeds = _parse([db2_feed()])
    assert set(feeds) == {("CSNX", "SCWT_TASK")}
    assert feeds[("CSNX", "SCWT_TASK")].id == "f1"


def test_schema_and_table_are_upper_cased():
    feeds = _parse([db2_feed(source_config={"schema": "csnx", "table": "scwt_task"})])
    assert set(feeds) == {("CSNX", "SCWT_TASK")}


def test_csv_feed_is_not_polled():
    """It has no CD table. Without this the poller would warn about a missing
    schema/table on every refresh -- ~114 feeds every 30s once the estate is converted."""
    assert _parse([db2_feed(source_type="csv", source_config={"file": "t.csv"})]) == {}


def test_csv_feed_is_skipped_even_if_it_still_carries_a_schema_and_table():
    """A converted feed may keep the old source_config keys around; source_type is what
    decides, not the leftovers."""
    assert _parse([db2_feed(source_type="csv")]) == {}


def test_source_type_match_is_case_insensitive():
    assert set(_parse([db2_feed(source_type="DB2")])) == {("CSNX", "SCWT_TASK")}


def test_missing_source_type_is_not_polled():
    item = db2_feed()
    del item["source_type"]
    assert _parse([item]) == {}


def test_db2_feed_without_schema_or_table_is_skipped():
    assert _parse([db2_feed(source_config={})]) == {}


def test_duplicate_source_tables_keep_the_first():
    feeds = _parse([db2_feed(id="a"), db2_feed(id="b")])
    assert feeds[("CSNX", "SCWT_TASK")].id == "a"


def test_mixed_list_keeps_only_the_db2_side():
    feeds = _parse([
        db2_feed(id="a"),
        db2_feed(id="b", source_type="csv", source_config={"file": "x.csv"}),
        db2_feed(id="c", source_config={"schema": "CSNX", "table": "SCWT_ITEM"}),
    ])
    assert sorted(f.id for f in feeds.values()) == ["a", "c"]
