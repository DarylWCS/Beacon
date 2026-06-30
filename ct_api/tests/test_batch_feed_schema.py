"""Validation tests for batch-feed create schema (pure pydantic, no DB)."""

import pytest
from pydantic import ValidationError

from app.schemas.batch_feed import BatchFeedCreate


def _payload(**override):
    data = dict(
        name="SCWT_ITEM",
        source_type="db2",
        source_config={"schema": "CSNX", "table": "SCWT_ITEM"},
        target_type="clickhouse",
        target_schema="public",
        target_table="item_master",
        load_mode="incremental",
        watermark_column="update_serial",
        schedule_cron="0 2 * * *",
        columns=[
            {"source_column": "ITEM_CODE", "target_column": "item_code", "target_type": "text", "ordinal": 0},
        ],
    )
    data.update(override)
    return data


def test_incremental_watermark_must_be_a_mapped_column():
    # 'update_serial' is the watermark but is not among the mapped target columns.
    with pytest.raises(ValidationError) as ei:
        BatchFeedCreate(**_payload())
    assert "watermark" in str(ei.value).lower()


def test_incremental_watermark_mapped_is_valid():
    cols = [
        {"source_column": "ITEM_CODE", "target_column": "item_code", "target_type": "text", "ordinal": 0},
        {"source_column": "UPDATE_SERIAL", "target_column": "update_serial", "target_type": "bigint", "ordinal": 1},
    ]
    feed = BatchFeedCreate(**_payload(columns=cols))
    assert feed.watermark_column == "update_serial"


def test_full_refresh_does_not_require_watermark_mapping():
    feed = BatchFeedCreate(**_payload(load_mode="full_refresh", watermark_column=None))
    assert feed.load_mode == "full_refresh"
