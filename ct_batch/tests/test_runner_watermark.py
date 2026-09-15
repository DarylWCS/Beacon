"""Tests for the incremental-watermark resolution guardrail in runner.py."""

from feed_loader import BatchFeed, BatchFeedColumn
from runner import _resolve_watermark_source


def _feed(cols, name="f"):
    return BatchFeed(
        id="i",
        name=name,
        source_type="db2",
        source_config={},
        target_schema="s",
        target_table="t",
        load_mode="incremental",
        schedule_cron="* * * * *",
        enabled=True,
        batch_size=10,
        auto_create_target=True,
        columns=cols,
    )


def test_resolve_returns_source_when_watermark_is_mapped():
    cols = [
        BatchFeedColumn(source_column="UPDATE_SERIAL", target_column="update_serial", target_type="bigint"),
    ]
    assert _resolve_watermark_source(_feed(cols), "update_serial") == "UPDATE_SERIAL"


def test_resolve_raises_clear_error_when_watermark_not_mapped():
    # Reproduces the SCWT_ITEM failure: watermark_column 'update_serial' is not
    # among the mapped columns, so it cannot resolve to a DB2 source column.
    cols = [
        BatchFeedColumn(source_column="ITEM_CODE", target_column="item_code", target_type="text"),
    ]
    try:
        _resolve_watermark_source(_feed(cols, name="SCWT_ITEM"), "update_serial")
    except ValueError as e:
        msg = str(e)
        assert "update_serial" in msg
        assert "SCWT_ITEM" in msg
        assert "mapped" in msg.lower()
    else:
        raise AssertionError("expected ValueError for unmapped watermark column")
