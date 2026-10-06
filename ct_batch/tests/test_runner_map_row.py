"""Tests for _map_row's guard against a feed column the source doesn't have."""

import pytest

from feed_loader import BatchFeed, BatchFeedColumn
from runner import _map_row


def _feed(cols):
    return BatchFeed(
        id="i",
        name="csnx-scwt_pallet",
        source_type="db2",
        source_config={},
        target_schema="ct_master",
        target_table="snapshot_pallet",
        load_mode="snapshot_append",
        schedule_cron="* * * * *",
        enabled=True,
        batch_size=10,
        auto_create_target=True,
        columns=cols,
    )


def test_maps_mapped_columns():
    feed = _feed([
        BatchFeedColumn(source_column="PALLET_ID", target_column="pallet_id", target_type="bigint"),
    ])
    assert _map_row({"PALLET_ID": 7}, feed) == {"pallet_id": 7}


def test_null_source_value_passes_through():
    """A real NULL is data, not drift -- only an *absent* column is an error."""
    feed = _feed([
        BatchFeedColumn(source_column="SHIP_ROUTE", target_column="ship_route", target_type="text"),
    ])
    assert _map_row({"SHIP_ROUTE": None}, feed) == {"ship_route": None}


def test_column_missing_from_source_names_the_column():
    feed = _feed([
        BatchFeedColumn(source_column="LOAD_LEVEL", target_column="load_level", target_type="integer"),
    ])
    with pytest.raises(RuntimeError, match="LOAD_LEVEL"):
        _map_row({"PALLET_ID": 7}, feed)
